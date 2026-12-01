from __future__ import annotations

import hashlib
import hmac
import json
import mimetypes
import os
import secrets
import asyncio
import sys
from io import BytesIO
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import urlparse

import httpx
from fastapi import Cookie, Depends, FastAPI, File, Form, Header, HTTPException, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image

from app.contracts.api import ReplayCreateRequestV1, RunCreateRequestV1, UnlockRequestV1
from app.core.config import ROOT, settings
from app.core.ids import opaque_id
from app.orchestration.controller import controller, initial_snapshot, source_digest
from app.storage.database import db, now_iso


app=FastAPI(title="RelayForge Agent Studio",version="0.1.0",docs_url="/api/docs",openapi_url="/api/openapi.json")
COOKIE="relayforge_cap"
PUBLIC_PATHS={"/api/health","/api/meta","/api/presets","/api/session","/api/openapi.json","/api/docs"}


def error(code:str,message:str,status:int,retryable:bool=False,stage:str|None=None,details:dict|None=None)->HTTPException:
    return HTTPException(status_code=status,detail={"schemaVersion":1,"code":code,"message":message,"retryable":retryable,"stage":stage,"evidence_ids":[],"details":details or {}})


@app.exception_handler(HTTPException)
async def http_error(_:Request,exc:HTTPException):
    if isinstance(exc.detail,dict) and exc.detail.get("schemaVersion")==1:
        return JSONResponse(exc.detail,status_code=exc.status_code)
    return JSONResponse({"schemaVersion":1,"code":"HTTP_ERROR","message":str(exc.detail),"retryable":False,"stage":None,"evidence_ids":[],"details":{}},status_code=exc.status_code)


@app.exception_handler(RequestValidationError)
async def validation_error(_:Request,exc:RequestValidationError):
    issues=[{"path":".".join(str(x) for x in e["loc"]),"message":e["msg"]} for e in exc.errors()]
    return JSONResponse({"schemaVersion":1,"code":"VALIDATION_ERROR","message":"Request did not match the strict contract.","retryable":False,"stage":"intake","evidence_ids":[],"details":{"issues":issues}},status_code=422)


@app.middleware("http")
async def security_headers(request:Request,call_next):
    if request.url.path.startswith("/api") and request.method not in {"GET","HEAD","OPTIONS"} and request.url.path not in {"/api/session"}:
        origin=request.headers.get("origin")
        if origin:
            parsed=urlparse(origin)
            expected=f"{request.url.scheme}://{request.headers.get('host')}"
            if f"{parsed.scheme}://{parsed.netloc}" != expected:
                return JSONResponse({"schemaVersion":1,"code":"ORIGIN_REJECTED","message":"Request origin is not authorized.","retryable":False,"stage":"authorization","evidence_ids":[],"details":{}},status_code=403)
    response=await call_next(request)
    response.headers.setdefault("X-Content-Type-Options","nosniff")
    response.headers.setdefault("Referrer-Policy","same-origin")
    response.headers.setdefault("Content-Security-Policy","default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'")
    return response


def _cap_hash(raw:str)->str:
    return hashlib.sha256(raw.encode()).hexdigest()


def session_dep(relayforge_cap:Annotated[str|None,Cookie(alias=COOKIE)]=None)->dict[str,Any]:
    if not relayforge_cap: raise error("SESSION_REQUIRED","Create a browser capability session first.",401)
    session=db.session_for_hash(_cap_hash(relayforge_cap))
    if not session: raise error("SESSION_INVALID","The capability session is invalid or expired.",401)
    return session


def owned_run(run_id:str,session:dict)->dict:
    snapshot=db.get_run(run_id,session["session_id"])
    if not snapshot: raise error("RUN_NOT_FOUND","Run not found.",404)
    return snapshot


@app.on_event("startup")
async def startup() -> None:
    settings.run_root.mkdir(parents=True,exist_ok=True)


@app.get("/api/health")
async def health():
    return {"schemaVersion":1,"status":"healthy","service":"relayforge","provider_calls":0,"checked_at":now_iso()}


@app.get("/api/meta")
async def meta():
    public_managed=bool(settings.allow_public_live and settings.openai_key_configured and settings.demo_access_token)
    image_resolved="gemini" if settings.gemini_key_configured and settings.image_provider=="auto" else ("openai" if settings.image_provider=="auto" else settings.image_provider)
    analyzer_resolved="gemini" if settings.gemini_key_configured and settings.style_analyzer=="auto" else ("openai" if settings.style_analyzer=="auto" else settings.style_analyzer)
    return {"schemaVersion":1,"product":"RelayForge Agent Studio","workflow_key":"thumbgen-v1","source_manifest_digest":source_digest(),"build_version":"0.1.0",
        "supported_agent_runtimes":["fixture","managed"],"public_selectable_agent_runtimes":["fixture", *(["managed"] if public_managed else [])],
        "public_live_runs_enabled":settings.allow_public_live,"managed_runtime_implemented":True,"openai_key_configured":settings.openai_key_configured,
        "gemini_key_configured":settings.gemini_key_configured,"youtube_key_configured":settings.youtube_key_configured,
        "image_provider_resolved":image_resolved,"style_analyzer_resolved":analyzer_resolved,"thumbnail_text_mode":settings.text_mode,
        "models":{"manager":settings.manager_model,"worker":settings.worker_model,"image":settings.image_model},
        "caps":{"text_requests":settings.text_call_cap,"image_requests":settings.image_call_cap,"concurrent_specialists":settings.max_concurrent_specialists},
        "live_validation":"requested" if settings.allow_live_validation else "not_requested","provider_calls":0}


@app.get("/api/presets")
async def presets():
    preset=json.loads((ROOT/"demo/golden/input/preset.json").read_text()) if (ROOT/"demo/golden/input/preset.json").exists() else {"preset_id":"preset_quick_commerce_001","display_name":"10-Minute Delivery: Profit or Hype?"}
    return {"schemaVersion":1,"presets":[preset]}


@app.post("/api/session",status_code=201)
async def create_session(response:Response,relayforge_cap:Annotated[str|None,Cookie(alias=COOKIE)]=None):
    if relayforge_cap:
        found=db.session_for_hash(_cap_hash(relayforge_cap))
        if found: return {"schemaVersion":1,"session_id":found["session_id"],"live_authorized":bool(found["live_authorized"]),"expires_at":found["expires_at"]}
    raw=secrets.token_urlsafe(32); record=db.create_session(_cap_hash(raw))
    response.set_cookie(COOKIE,raw,httponly=True,samesite="strict",secure=False,path="/api",max_age=43200)
    return {"schemaVersion":1,**record}


@app.post("/api/session/unlock")
async def unlock(body:UnlockRequestV1,session:dict=Depends(session_dep)):
    configured=settings.demo_access_token
    supplied=body.demo_access_token
    allowed=bool(settings.allow_public_live and configured and hmac.compare_digest(supplied,configured))
    supplied=""
    if not allowed: raise error("LIVE_UNLOCK_REJECTED","Live session unlock was rejected.",403)
    db.authorize_session(session["session_id"])
    return {"schemaVersion":1,"live_authorized":True}


@app.post("/api/references",status_code=201)
async def register_reference(file:UploadFile=File(...),role:str=Form(...),label:str=Form(...),subject_role:str|None=Form(None),
    intended_use:str=Form("Role-bounded visual reference"),forbidden_uses_json:str=Form("[]"),license_status:str=Form("unknown"),consent_status:str=Form("unknown"),session:dict=Depends(session_dep)):
    if role not in {"identity","style","topic"}: raise error("REFERENCE_ROLE_INVALID","Reference role must be identity, style, or topic.",422)
    raw=await file.read(10_485_761)
    if len(raw)>10_485_760: raise error("REFERENCE_TOO_LARGE","Reference exceeds 10 MiB.",413)
    try:
        image=Image.open(BytesIO(raw)); image.verify(); image=Image.open(BytesIO(raw)).convert("RGB")
    except Exception: raise error("REFERENCE_DECODE_FAILED","Reference is not a supported image.",415)
    if image.width>8192 or image.height>8192: raise error("REFERENCE_DIMENSIONS_INVALID","Reference dimensions exceed the limit.",413)
    out=BytesIO(); image.save(out,"PNG",optimize=True); data=out.getvalue()
    existing=db.references_for_session(session["session_id"]); index=len(existing); role_count=sum(1 for r in existing if r["role"]==role)+1
    slug=(subject_role or ("host" if role=="identity" else f"{role_count:02d}")).lower().replace(" ","-")
    ref_id=opaque_id("ref"); run_dir=settings.run_root/"drafts"/session["session_id"]; run_dir.mkdir(parents=True,exist_ok=True); path=run_dir/f"{ref_id}.png"; path.write_bytes(data)
    try: forbidden=json.loads(forbidden_uses_json)
    except json.JSONDecodeError: raise error("REFERENCE_FORBIDDEN_USES_INVALID","forbidden_uses_json must be a JSON array.",422)
    public_allowed=license_status in {"owned","licensed","public_domain"} and consent_status in {"confirmed","not_required"}
    meta={"reference_id":ref_id,"tag":f"@ref:{role}-{slug}","role":role,"label":label,"subject_role":subject_role,"intended_use":intended_use,
        "forbidden_uses":forbidden,"order_index":index,"priority":100-index,"source_uri":f"reference://{ref_id}","mime_type":"image/png","size_bytes":len(data),
        "width":image.width,"height":image.height,"content_sha256":hashlib.sha256(data).hexdigest(),"trust_class":"user","license_status":license_status,
        "consent_status":consent_status,"public_demo_allowed":public_allowed,"evidence_ids":[]}
    db.add_reference(session["session_id"],meta,path)
    warnings=[] if public_allowed else ["Unknown or incomplete rights block public live use."]
    return {"schemaVersion":1,"run_id":None,"reference":meta,"preview_url":f"/api/references/{ref_id}/content","warnings":warnings}


@app.get("/api/references/{reference_id}/content")
async def reference_content(reference_id:str,session:dict=Depends(session_dep)):
    found=db.reference(reference_id,session["session_id"])
    if not found: raise error("REFERENCE_NOT_FOUND","Reference not found.",404)
    return FileResponse(found[1],media_type=found[0]["mime_type"],headers={"Cache-Control":"private, immutable"})


def fixture_references()->list[dict]:
    ledger=json.loads((ROOT/"demo/golden/input/asset_ledger.json").read_text())
    result=[]
    for item in ledger["assets"]:
        ref={**item,"label":item["tag"].removeprefix("@ref:").replace("-"," ").title(),"priority":100-item["order_index"],
            "source_uri":f"reference://{item['reference_id']}","evidence_ids":[],"preview_url":f"/fixture-assets/{Path(item['relative_path']).name}"}
        result.append(ref)
    return result


@app.post("/api/runs",status_code=202)
async def create_run(body:RunCreateRequestV1,idempotency_key:Annotated[str|None,Header(alias="Idempotency-Key")]=None,session:dict=Depends(session_dep)):
    if not idempotency_key or not 16<=len(idempotency_key)<=128: raise error("IDEMPOTENCY_KEY_REQUIRED","Idempotency-Key must contain 16–128 characters.",422)
    canonical=body.model_dump_json(exclude_none=False); request_hash=hashlib.sha256(canonical.encode()).hexdigest()
    old=db.find_idempotent(session["session_id"],idempotency_key)
    if old:
        if old[1]!=request_hash: raise error("IDEMPOTENCY_CONFLICT","Idempotency key was already used with different request bytes.",409)
        snap=owned_run(old[0],session); return {"schemaVersion":1,"run_id":old[0],"status":"CREATED","snapshot_url":f"/api/runs/{old[0]}","events_url":f"/api/runs/{old[0]}/events?after=0","stream_url":None,"agent_runtime":snap["agent_runtime"],"truth_labels":snap["truth_labels"]}
    if body.agent_runtime=="managed":
        if not settings.allow_public_live or not settings.openai_key_configured or not bool(session["live_authorized"]):
            raise error("LIVE_NOT_AUTHORIZED","Managed runs require configured public live access and an unlocked session.",403)
    run_id=opaque_id("run")
    if body.input_mode=="golden_preset": refs=fixture_references()
    else:
        try: refs=db.claim_references(run_id,session["session_id"],body.reference_ids)
        except ValueError: raise error("REFERENCE_UNAVAILABLE","A submitted reference is missing, foreign, or already claimed.",422)
        roles=[r["role"] for r in refs]
        if not all(role in roles for role in ("identity","style","topic")):
            raise error("REFERENCE_COVERAGE_REQUIRED","Manual runs require identity, style, and topic references.",422)
        if body.agent_runtime=="managed" and not all(ref["public_demo_allowed"] for ref in refs):
            raise error("REFERENCE_RIGHTS_REQUIRED","Managed public runs require confirmed rights and consent for every reference.",422)
        refs=sorted(refs,key=lambda r:({"identity":0,"style":1,"topic":2}[r["role"]],r["order_index"]))
        for i,ref in enumerate(refs): ref["order_index"]=i
    request=body.model_dump(mode="json"); snapshot=initial_snapshot(run_id,body.agent_runtime,refs,request)
    db.create_run(snapshot,session["session_id"],idempotency_key,request_hash)
    db.append_event(snapshot,"run.created","controller",run_id,{"workflow_key":"thumbgen-v1","runtime":body.agent_runtime})
    controller.start(run_id)
    return {"schemaVersion":1,"run_id":run_id,"status":"CREATED","snapshot_url":f"/api/runs/{run_id}","events_url":f"/api/runs/{run_id}/events?after=0","stream_url":None,"agent_runtime":body.agent_runtime,"truth_labels":snapshot["truth_labels"]}


@app.get("/api/runs/{run_id}")
async def get_run(run_id:str,session:dict=Depends(session_dep)): return owned_run(run_id,session)


@app.get("/api/runs/{run_id}/events")
async def get_events(run_id:str,after:int=0,session:dict=Depends(session_dep)):
    snapshot=owned_run(run_id,session); events=db.events_after(run_id,max(after,0))
    return {"schemaVersion":1,"run_id":run_id,"after":after,"events":events,"next_after":events[-1]["seq"] if events else after,"last_event_seq":snapshot["last_event_seq"],"snapshot_revision":snapshot["revision"]}


@app.post("/api/runs/{run_id}/cancel",status_code=202)
async def cancel_run(run_id:str,session:dict=Depends(session_dep)):
    snapshot=owned_run(run_id,session)
    if snapshot["status"] in {"COMPLETED","FAILED","CANCELLED"}: return {"schemaVersion":1,"run_id":run_id,"status":snapshot["status"]}
    db.request_cancel(run_id); snapshot["status"]="CANCELLING"; db.append_event(snapshot,"run.cancelling","controller",run_id,{"message":"Cancellation requested."})
    return {"schemaVersion":1,"run_id":run_id,"status":"CANCELLING"}


@app.post("/api/runs/{source_run_id}/replay",status_code=202)
async def replay(source_run_id:str,body:ReplayCreateRequestV1,idempotency_key:Annotated[str|None,Header(alias="Idempotency-Key")]=None,session:dict=Depends(session_dep)):
    source=owned_run(source_run_id,session)
    if source["status"]!="COMPLETED" or source["agent_runtime"]!="managed" or not source.get("bundle",{}).get("verified"):
        raise error("REPLAY_SOURCE_INELIGIBLE","Replay requires a verified completed managed run.",409)
    raise error("REPLAY_PACK_PENDING","Replay pack recording is not available for this source run.",409)


@app.get("/api/runs/{run_id}/plan")
async def plan(run_id:str,session:dict=Depends(session_dep)):
    owned_run(run_id,session); workflow=json.loads((ROOT/"skills/thumbgen/workflow.json").read_text()); return {"schemaVersion":1,"run_id":run_id,"plan":workflow}


@app.get("/api/runs/{run_id}/tasks")
async def tasks(run_id:str,session:dict=Depends(session_dep)):
    snapshot=owned_run(run_id,session); return {"schemaVersion":1,"run_id":run_id,"tasks":snapshot["tasks"]}


@app.get("/api/runs/{run_id}/agents")
async def agents(run_id:str,session:dict=Depends(session_dep)):
    snapshot=owned_run(run_id,session); return {"schemaVersion":1,"run_id":run_id,"agents":snapshot["agents"]}


@app.get("/api/runs/{run_id}/artifacts")
async def artifacts(run_id:str,session:dict=Depends(session_dep)):
    owned_run(run_id,session); return {"schemaVersion":1,"run_id":run_id,"artifacts":db.artifacts_for_run(run_id)}


@app.get("/api/artifacts/{artifact_id}")
async def artifact_meta(artifact_id:str,session:dict=Depends(session_dep)):
    found=db.artifact(artifact_id)
    if not found or not db.get_run(found[0]["run_id"],session["session_id"]): raise error("ARTIFACT_NOT_FOUND","Artifact not found.",404)
    return found[0]


@app.get("/api/artifacts/{artifact_id}/content")
async def artifact_content(artifact_id:str,session:dict=Depends(session_dep)):
    found=db.artifact(artifact_id)
    if not found or not db.get_run(found[0]["run_id"],session["session_id"]): raise error("ARTIFACT_NOT_FOUND","Artifact not found.",404)
    return FileResponse(found[1],media_type=found[0]["mime_type"],filename=found[0]["logical_name"],headers={"Cache-Control":"private, immutable"})


@app.get("/api/runs/{run_id}/references")
async def run_references(run_id:str,session:dict=Depends(session_dep)):
    snapshot=owned_run(run_id,session); return {"schemaVersion":1,"run_id":run_id,"references":snapshot["references"]}


@app.get("/api/runs/{run_id}/evidence")
async def evidence(run_id:str,session:dict=Depends(session_dep)):
    owned_run(run_id,session); return {"schemaVersion":1,"run_id":run_id,"evidence":[{"evidence_id":"ev_fixture_topic_001","observation":"Topic evidence is synthetic and untrusted.","source_id":"etl_snapshot.json","is_inference":False}]}


@app.get("/api/runs/{run_id}/bundle")
async def bundle(run_id:str,session:dict=Depends(session_dep)):
    owned_run(run_id,session); found=db.bundle(run_id)
    if not found: raise error("BUNDLE_NOT_READY","Verified bundle is not ready.",409,True,"bundle_verify")
    return FileResponse(found[0],media_type="application/zip",filename=f"relayforge-{run_id}.zip",headers={"ETag":f'"{found[1]}"',"Cache-Control":"private, immutable"})


@app.post("/api/youtube/import")
async def youtube_import(payload:dict,session:dict=Depends(session_dep)):
    channel=str(payload.get("channel","")).strip()
    if not channel: raise error("YOUTUBE_CHANNEL_REQUIRED","Enter a channel URL or handle.",422)
    if channel.startswith("@"):
        channel_url=f"https://www.youtube.com/{channel}/videos"; handle=channel.lstrip("@")
    else:
        parsed=urlparse(channel if "://" in channel else f"https://www.youtube.com/@{channel}/videos")
        if parsed.scheme!="https" or parsed.hostname not in {"youtube.com","www.youtube.com"}:
            raise error("YOUTUBE_CHANNEL_INVALID","Only public youtube.com channel URLs or handles are allowed.",422)
        if not (parsed.path.startswith("/@") or parsed.path.startswith("/channel/")):
            raise error("YOUTUBE_CHANNEL_INVALID","Use a public channel URL or @handle, not an arbitrary video or playlist URL.",422)
        channel_url=f"https://www.youtube.com{parsed.path.rstrip('/')}/videos" if not parsed.path.endswith("/videos") else channel
        handle=next((part.lstrip("@") for part in parsed.path.split("/") if part.startswith("@")),"")
    if not settings.youtube_key_configured:
        process=await asyncio.create_subprocess_exec(sys.executable,"-m","yt_dlp","--dump-single-json","--playlist-end","6","--skip-download","--no-warnings",channel_url,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.DEVNULL)
        try: stdout,_=await asyncio.wait_for(process.communicate(),timeout=30)
        except TimeoutError:
            process.kill(); await process.wait(); stdout=b""
        if process.returncode==0 and stdout:
            try: collected=json.loads(stdout)
            except json.JSONDecodeError: collected={}
            videos=[]
            for item in (collected.get("entries") or [])[:6]:
                thumbnails=[thumb.get("url") for thumb in item.get("thumbnails",[]) if isinstance(thumb,dict) and str(thumb.get("url","")).startswith(("https://i.ytimg.com/","https://i1.ytimg.com/","https://i2.ytimg.com/","https://i3.ytimg.com/","https://i4.ytimg.com/"))]
                videos.append({"video_id":item.get("id"),"title":item.get("title"),"thumbnail":thumbnails[-1] if thumbnails else None,"view_count":item.get("view_count"),"published_at":item.get("upload_date")})
            if videos:
                return {"schemaVersion":1,"collector":"yt_dlp_public_metadata","channel":{"channel_id":collected.get("channel_id"),"title":collected.get("channel") or collected.get("uploader"),"thumbnail":None},"videos":videos,"warnings":["No-key public metadata collector used; transcripts and thumbnails are best-effort. Confirm imported references before a run."]}
        raise HTTPException(status_code=503,detail={"schemaVersion":1,"code":"YOUTUBE_PUBLIC_COLLECTOR_BLOCKED","message":"YouTube blocked the bounded no-key collector; use manual uploads.","retryable":False,"stage":"youtube_import","evidence_ids":[],"details":{"manual_fallback":True,"collector":"yt_dlp_public_metadata"}})
    if not handle:
        raise error("YOUTUBE_HANDLE_REQUIRED","Official import currently requires a channel @handle.",422)
    async with httpx.AsyncClient(timeout=15) as client:
        response=await client.get("https://www.googleapis.com/youtube/v3/channels",params={"part":"snippet,contentDetails","forHandle":handle,"key":os.environ["YOUTUBE_API_KEY"]})
    if response.status_code!=200: raise error("YOUTUBE_IMPORT_FAILED","YouTube metadata import failed; use manual uploads.",503,False,"youtube_import")
    items=response.json().get("items",[])
    if not items: raise error("YOUTUBE_CHANNEL_NOT_FOUND","No public channel matched that input.",404)
    item=items[0]
    playlist_id=item["contentDetails"]["relatedPlaylists"]["uploads"]
    async with httpx.AsyncClient(timeout=15) as client:
        playlist=await client.get("https://www.googleapis.com/youtube/v3/playlistItems",params={"part":"snippet,contentDetails","playlistId":playlist_id,"maxResults":6,"key":os.environ["YOUTUBE_API_KEY"]})
    if playlist.status_code!=200: raise error("YOUTUBE_IMPORT_FAILED","YouTube video metadata import failed; use manual uploads.",503,False,"youtube_import")
    videos=[{"video_id":entry["contentDetails"]["videoId"],"title":entry["snippet"]["title"],"thumbnail":entry["snippet"].get("thumbnails",{}).get("medium",{}).get("url"),"published_at":entry["snippet"].get("publishedAt"),"view_count":None} for entry in playlist.json().get("items",[])[:6]]
    return {"schemaVersion":1,"collector":"youtube_data_api_v3","channel":{"channel_id":item["id"],"title":item["snippet"]["title"],"thumbnail":item["snippet"].get("thumbnails",{}).get("medium",{}).get("url")},"videos":videos,"warnings":["Official public metadata imported. Confirm or upload identity, style, and topic references before a run."]}


assets=ROOT/"demo/golden/input/assets"
if assets.exists(): app.mount("/fixture-assets",StaticFiles(directory=assets),name="fixture-assets")

static_dir=ROOT/"app/static"
if static_dir.exists():
    app.mount("/assets",StaticFiles(directory=static_dir/"assets"),name="assets")


@app.get("/{path:path}",include_in_schema=False)
async def spa(path:str):
    index=static_dir/"index.html"
    if index.exists(): return FileResponse(index)
    return JSONResponse({"message":"Frontend build missing. Run npm run build."},status_code=503)
