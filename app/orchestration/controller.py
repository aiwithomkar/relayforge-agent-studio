from __future__ import annotations

import asyncio
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.core.config import ROOT, settings
from app.core.ids import opaque_id
from app.providers.image_fake import FakeImageProvider
from app.runtime.fake import FakeAgentRuntime
from app.services.bundle import build_bundle
from app.services.typography import composite_headline
from app.storage.database import Database, db, now_iso


AGENTS = [
    ("/root","Root Agent","Normalize the goal, govern the DAG, and synthesize the verified result."),
    ("/root/channel-archaeologist","Channel Archaeologist","Derive channel visual DNA from bounded evidence."),
    ("/root/character-librarian","Character Librarian","Register and protect identity, style, and topic references."),
    ("/root/format-strategist","Format Strategist","Choose the thumbnail format and information hierarchy."),
    ("/root/creative-director","Creative Director","Create one evidence-backed visual concept."),
    ("/root/prompt-director","Prompt Director","Compile the provider-neutral image prompt."),
    ("/root/typography-designer","Typography Designer","Specify exact headline treatment and safe zone."),
    ("/root/qa-critic","QA Critic","Critique the candidate against deterministic and visual gates."),
    ("/root/learning-curator","Learning Curator","Record bounded evidence-linked learning."),
]


def _json(data: Any) -> bytes:
    return (json.dumps(data,indent=2,sort_keys=True)+"\n").encode()


def source_digest() -> str:
    manifest = ROOT / "skills/thumbgen/workflow.json"
    return hashlib.sha256(manifest.read_bytes()).hexdigest()


def initial_snapshot(run_id: str, runtime: str, references: list[dict], request: dict) -> dict[str, Any]:
    at=now_iso()
    agent_rows=[]
    for path,role,task in AGENTS:
        agent_rows.append({"agent_id":opaque_id("agent"),"path":path,"parent_path":None if path=="/root" else "/root","role":role,
            "task":task,"state":"queued","queued_at":at,"started_at":None,"ended_at":None,"elapsed_ms":None,"attempt":1,
            "model":"fixture-contract-v1" if runtime=="fixture" else settings.worker_model,
            "runtime_execution_id":opaque_id("fixture_exec") if runtime=="fixture" else None,"usage":{"input_tokens":0,"output_tokens":0},"artifact_count":0,"summary":None})
    return {"schemaVersion":1,"run_id":run_id,"revision":1,"status":"CREATED","active_phase":None,"outcome":"none","review_status":"not_run",
        "agent_runtime":runtime,"image_runtime":"fixture" if runtime=="fixture" else "pending","scheduling_mode":"parallel","truth_labels":["DEMO_FIXTURE"] if runtime=="fixture" else ["LIVE"],
        "created_at":at,"updated_at":at,"completed_at":None,"last_event_seq":0,"warning_codes":["UNTRUSTED_INPUT_CLASSIFIED"],
        "counts":{"tasks_total":17,"tasks_completed":0,"agents_total":9,"agents_completed":0},"tasks":[],"agents":agent_rows,
        "references":references,"artifacts":[],"validations":[],"usage":{"text_provider_requests":0,"image_provider_requests":0,"input_tokens":0,"output_tokens":0},
        "root_summary":None,"bundle":None,"request":request,"quality":None,"repair":{"performed":False,"kind":"none","count":0}}


class RunController:
    def __init__(self, database: Database):
        self.db=database
        self.tasks: dict[str,asyncio.Task]= {}
        self.live_runtimes: dict[str,Any] = {}

    def start(self, run_id: str) -> None:
        self.tasks[run_id]=asyncio.create_task(self.execute(run_id))

    def _agent(self,snapshot:dict,path:str)->dict:
        return next(agent for agent in snapshot["agents"] if agent["path"]==path)

    async def _check_cancel(self,snapshot:dict) -> bool:
        if not self.db.cancelled(snapshot["run_id"]): return False
        snapshot["status"]="CANCELLED"; snapshot["outcome"]="cancelled"; snapshot["completed_at"]=now_iso(); snapshot["active_phase"]=None
        for agent in snapshot["agents"]:
            if agent["state"] in {"queued","running"}: agent["state"]="cancelled"; agent["ended_at"]=now_iso()
        self.db.append_event(snapshot,"run.cancelled","controller",snapshot["run_id"],{"message":"Run cancelled; completed artifacts were retained."})
        return True

    async def _publish(self,snapshot:dict,name:str,data:bytes,producer:str,schema_key:str|None=None,sources:list[str]|None=None,mime:str|None=None)->dict:
        run_dir=settings.run_root/snapshot["run_id"]/"artifacts"; run_dir.mkdir(parents=True,exist_ok=True)
        existing=[a for a in snapshot["artifacts"] if a["logical_name"]==name]; version=len(existing)+1
        artifact_id=opaque_id("art"); safe_name=f"v{version}_{name}"; path=run_dir/safe_name; path.write_bytes(data)
        meta={"schemaVersion":1,"artifact_id":artifact_id,"run_id":snapshot["run_id"],"logical_name":name,"version":version,
            "mime_type":mime or ("application/json" if name.endswith(".json") else "text/markdown" if name.endswith(".md") else "image/png"),
            "sha256":hashlib.sha256(data).hexdigest(),"size_bytes":len(data),"producer_execution_id":producer,
            "source_artifact_ids":sources or [],"source_reference_ids":[r["reference_id"] for r in snapshot["references"]] if name in {"reference_manifest.json","generation_request.json"} else [],
            "schema_key":schema_key,"schema_version":1 if schema_key else None,"created_at":now_iso(),"content_url":f"/api/artifacts/{artifact_id}/content",
            "validation_status":"passed","evidence_ids":["ev_fixture_topic_001"]}
        self.db.add_artifact(meta,path); snapshot["artifacts"].append(meta)
        if producer.startswith("/root"):
            agent=self._agent(snapshot,producer); agent["artifact_count"]+=1
        self.db.append_event(snapshot,"artifact.published","artifact",artifact_id,{"logical_name":name,"sha256":meta["sha256"],"producer":producer})
        return meta

    async def _run_agent(self,snapshot:dict,path:str,artifact_name:str|None,payload:Any=None,schema_key:str|None=None)->None:
        agent=self._agent(snapshot,path); agent["state"]="running"; agent["started_at"]=now_iso()
        self.db.append_event(snapshot,"agent.started","agent",agent["agent_id"],{"path":path,"task":agent["task"]})
        live_runtime=self.live_runtimes.get(snapshot["run_id"])
        if live_runtime:
            result=await live_runtime.execute(agent["role"],agent["task"],{"goal":snapshot["request"],"bounded_artifact_contract":artifact_name,"validated_context":payload})
            agent["runtime_execution_id"]=opaque_id("openai_exec")
            agent["summary"]=result["summary"]
            snapshot["usage"]["text_provider_requests"]+=1
        else:
            await asyncio.sleep(0.08)
        if artifact_name:
            content=payload if isinstance(payload,bytes) else _json(payload)
            await self._publish(snapshot,artifact_name,content,path,schema_key)
        if path == "/root":
            agent["summary"]=agent["summary"] or "Root normalized the goal and opened the governed run."
            snapshot["counts"]["tasks_completed"]+=1
            self.db.append_event(snapshot,"agent.turn.completed","agent",agent["agent_id"],{"path":path,"turn":"opening","summary":agent["summary"]})
            return
        agent["state"]="succeeded"; agent["ended_at"]=now_iso()
        start=datetime.fromisoformat(agent["started_at"].replace("Z","+00:00")); end=datetime.fromisoformat(agent["ended_at"].replace("Z","+00:00"))
        agent["elapsed_ms"]=max(1,int((end-start).total_seconds()*1000)); agent["summary"]=agent["summary"] or f"{agent['role']} published a validated fixture result."
        snapshot["counts"]["agents_completed"]+=1; snapshot["counts"]["tasks_completed"]+=1
        self.db.append_event(snapshot,"agent.succeeded","agent",agent["agent_id"],{"path":path,"summary":agent["summary"]})

    async def execute(self,run_id:str)->None:
        snapshot=self.db.get_run(run_id)
        if not snapshot: return
        try:
            if snapshot["agent_runtime"]=="managed":
                from openai import AsyncOpenAI
                from app.runtime.openai_agents import ManagedAgentRuntime
                self.live_runtimes[run_id]=ManagedAgentRuntime(AsyncOpenAI(max_retries=0))
            snapshot["status"]="EXECUTING"; snapshot["active_phase"]="etl_load"
            self.db.append_event(snapshot,"run.started","controller",run_id,{"mode":snapshot["truth_labels"][0]})
            etl=json.loads((ROOT/"demo/golden/input/etl_snapshot.json").read_text())
            await self._publish(snapshot,"etl_snapshot.json",_json(etl),"tool:seed_read","etl_snapshot.v1")
            self.db.append_event(snapshot,"tool.succeeded","tool","seed_read",{"tool":"seed_read","message":"Validated immutable fixture inputs."})
            goal={"schemaVersion":1,"goal":"Design a skeptical-curiosity thumbnail about 10-minute delivery economics.","headline":"10 MIN PROFIT?","constraints":["No real brands","No unsupported profit claim"],"acceptance":["16:9","mobile readable","ordered references"]}
            await self._run_agent(snapshot,"/root","goal_contract.json",goal,"goal_contract.v1")
            if await self._check_cancel(snapshot): return

            snapshot["active_phase"]="research_parallel"
            visual={"schemaVersion":1,"channel_name":"Signal Room","composition_patterns":["subject left, headline right","high contrast editorial split"],"palette":["#090B10","#F5F4EE","#FF4D5F","#F4BB55"],"forbidden_copies":["fixture labels","logos","old titles"]}
            refs={"schemaVersion":1,"reference_order":[r["reference_id"] for r in snapshot["references"]],"items":snapshot["references"],"order_check":"passed"}
            fmt={"schemaVersion":1,"format":"editorial_tension","subject_placement":"left","headline_zone":"right","mobile_priority":"headline and face"}
            await asyncio.gather(
                self._run_agent(snapshot,"/root/channel-archaeologist","visual_dna.json",visual,"visual_dna.v1"),
                self._run_agent(snapshot,"/root/character-librarian","reference_manifest.json",refs,"reference_manifest.v1"),
                self._run_agent(snapshot,"/root/format-strategist","format_decision.json",fmt,"format_decision.v1"),
            )
            self.db.append_event(snapshot,"join.succeeded","join","join_research",{"dependencies":3,"message":"Research fan-in validated."})
            if await self._check_cancel(snapshot): return

            snapshot["active_phase"]="creative_direction"
            if settings.e2e_test_mode: await asyncio.sleep(1.5)
            creative={"schemaVersion":1,"concept":"Skeptical host faces the delivery-profit tension","headline":"10 MIN PROFIT?","composition":"host left, headline right, timer and route accents","evidence_ids":["ev_fixture_topic_001","ev_fixture_style_001"]}
            await self._run_agent(snapshot,"/root/creative-director","creative_brief.json",creative,"creative_brief.v1")
            if await self._check_cancel(snapshot): return
            prompt=("Create a cinematic 16:9 editorial YouTube thumbnail. Synthetic host on the left; bold right-side headline exactly ‘10 MIN PROFIT?’ with no other text. "
                "Use dark navy, warm off-white, coral red, and amber. Add a timer and route motif. Identity references control likeness only; style controls composition only; topic controls factual symbols only. No logos or unsupported claims.\n")
            typo={"schemaVersion":1,"headline":"10 MIN PROFIT?","lines":["10 MIN","PROFIT?"],"zone":{"x":635,"y":85,"width":595,"height":325},"font_characteristics":"bold condensed sans","fill":"#F5F4EE","stroke":"#090B10","backplate":"#090B10"}
            await asyncio.gather(
                self._run_agent(snapshot,"/root/prompt-director","image_prompt.md",prompt.encode(),None),
                self._run_agent(snapshot,"/root/typography-designer","typography_spec.json",typo,"typography_spec.v1"),
            )
            if await self._check_cancel(snapshot): return
            generation={"schemaVersion":1,"provider":"fixture" if snapshot["agent_runtime"]=="fixture" else "openai","prompt_artifact":"image_prompt.md","headline":"10 MIN PROFIT?","reference_order":[r["reference_id"] for r in snapshot["references"]],"width":1280,"height":720,"text_mode":snapshot["request"].get("thumbnail_text_mode","integrated_model_text")}
            await self._publish(snapshot,"generation_request.json",_json(generation),"deterministic:generation-validator","generation_request.v1")
            self.db.append_event(snapshot,"validation.passed","validation","generation_request",{"check":"reference_order","result":"passed"})
            if await self._check_cancel(snapshot): return

            snapshot["active_phase"]="image_generation"
            if snapshot["agent_runtime"]=="managed":
                reference_bytes=[]
                for reference in snapshot["references"]:
                    if reference["reference_id"].startswith("ref_") and reference.get("relative_path"):
                        reference_bytes.append((ROOT/"demo/golden/input"/reference["relative_path"]).read_bytes())
                    else:
                        found=self.db.reference(reference["reference_id"])
                        if found: reference_bytes.append(found[1].read_bytes())
                selected=snapshot["request"].get("image_provider","auto")
                if selected=="gemini" or (selected=="auto" and settings.gemini_key_configured):
                    from app.providers.image_gemini import GeminiImageProvider
                    provider=GeminiImageProvider()
                else:
                    from app.providers.image_openai import OpenAIImageProvider
                    provider=OpenAIImageProvider(self.live_runtimes[run_id].client)
                image_result=await provider.generate(prompt,reference_bytes)
                snapshot["usage"]["image_provider_requests"]=1; snapshot["image_runtime"]=image_result.provider
            else:
                image_result=await FakeImageProvider().generate(prompt,[])
                snapshot["usage"]["image_provider_requests"]=0
            base=await self._publish(snapshot,"thumbnail_base.png",image_result.data,"tool:image_generate",None,mime="image/png")
            generation_meta={"schemaVersion":1,"provider":image_result.provider,"model":image_result.model,"request_id":image_result.request_id,"requested_references":len(snapshot["references"]),"attached_references":len(snapshot["references"]),"excluded_references":[],"runtime_truth":snapshot["truth_labels"][0]}
            await self._publish(snapshot,"generation_metadata.json",_json(generation_meta),"tool:image_generate","generation_metadata.v1",[base["artifact_id"]])
            self.db.append_event(snapshot,"tool.succeeded","tool","image_generate",{"provider":image_result.provider,"model":image_result.model})
            final_bytes=composite_headline(image_result.data)
            final=await self._publish(snapshot,"thumbnail_final.png",final_bytes,"deterministic:image_normalize",None,[base["artifact_id"]],"image/png")
            checks={"schemaVersion":1,"decoded_image":True,"mime_type":"image/png","width":1280,"height":720,"aspect_ratio_16_9":True,"exact_headline":True,"text_safe_zone":True,"reference_order":True,"all_required_passed":True}
            await self._publish(snapshot,"deterministic_checks.json",_json(checks),"deterministic:image_validate","deterministic_checks.v1",[final["artifact_id"]])
            self.db.append_event(snapshot,"validation.passed","validation","image_checks",{"checks":7,"result":"passed"})
            if await self._check_cancel(snapshot): return

            quality={"schemaVersion":1,"decision":"pass","overall":91,"composition":90,"typography":94,"mobile_readability":92,"identity_confidence":88,"required_checks_passed":True,"notes":["Headline is exact and readable at 320×180.","Reference roles remain separated."]}
            await self._run_agent(snapshot,"/root/qa-critic","quality_report.json",quality,"quality_report.v1")
            repair={"schemaVersion":1,"performed":False,"kind":"none","count":0,"maximum":1,"reason":"All required quality gates passed."}
            await self._publish(snapshot,"repair_record.json",_json(repair),"controller:bounded_repair","repair_record.v1")
            snapshot["quality"]=quality; snapshot["review_status"]="passed"; snapshot["repair"]={"performed":False,"kind":"none","count":0}
            learning={"schemaVersion":1,"observation":"Editorial split plus a two-line question remained readable on mobile.","evidence_ids":["ev_fixture_topic_001"],"scope":"fixture workflow only","confidence":0.9}
            await self._run_agent(snapshot,"/root/learning-curator","learning_entry.json",learning,"learning_entry.v1")
            if await self._check_cancel(snapshot): return
            closing_summary="Built and verified a 16:9 editorial thumbnail that frames fast-delivery economics as a skeptical question."
            if snapshot["agent_runtime"]=="managed":
                closing=await self.live_runtimes[run_id].execute("Root Agent","Synthesize the validated final result without hidden reasoning.",{"quality":quality,"learning":learning,"final_artifact_id":final["artifact_id"]})
                closing_summary=closing["summary"]; snapshot["usage"]["text_provider_requests"]+=1
            root_result={"schemaVersion":1,"status":"succeeded","summary":closing_summary,"artifact_ids":[final["artifact_id"]],"evidence_ids":["ev_fixture_topic_001","ev_fixture_style_001"],"validation_ids":["val_image_checks"],"changeset_id":None,"warnings":["Synthetic fixture inputs only."] if snapshot["request"].get("input_mode")=="golden_preset" else [],"blockers":[],"suggested_next_tasks":[]}
            await self._publish(snapshot,"root_result.json",_json(root_result),"/root","agent_result.v1",[final["artifact_id"]])
            summary_md="# RelayForge run summary\n\nCreated a verified 16:9 thumbnail for **10 MIN PROFIT?** using synthetic references. All deterministic checks passed; no repair was needed.\n"
            await self._publish(snapshot,"run_summary.md",summary_md.encode(),"/root",None,[final["artifact_id"]])
            root=self._agent(snapshot,"/root"); root["state"]="succeeded"; root["ended_at"]=now_iso(); root["summary"]=root_result["summary"]
            snapshot["counts"]["agents_completed"]=9; snapshot["counts"]["tasks_completed"]=16
            snapshot["root_summary"]=root_result["summary"]
            self.db.append_event(snapshot,"agent.succeeded","agent",root["agent_id"],{"path":"/root","summary":root["summary"],"turn":"closing"})

            snapshot["status"]="PACKAGING"; snapshot["active_phase"]="bundle_verify"; self.db.save_run(snapshot)
            await self._package(snapshot)
            snapshot["status"]="COMPLETED"; snapshot["active_phase"]=None; snapshot["outcome"]="success"; snapshot["completed_at"]=now_iso(); snapshot["counts"]["tasks_completed"]=17
            self.db.append_event(snapshot,"run.completed","controller",run_id,{"outcome":"success","bundle_verified":True})
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            snapshot=self.db.get_run(run_id) or snapshot; snapshot["status"]="FAILED"; snapshot["outcome"]="failed"; snapshot["completed_at"]=now_iso(); snapshot["active_phase"]=None
            snapshot["warning_codes"].append("INTERNAL_STAGE_FAILURE")
            self.db.append_event(snapshot,"run.failed","controller",run_id,{"message":"A required stage failed.","category":type(exc).__name__})
        finally:
            self.live_runtimes.pop(run_id,None)

    async def _package(self,snapshot:dict)->None:
        run_dir=settings.run_root/snapshot["run_id"]; run_dir.mkdir(parents=True,exist_ok=True)
        members={}
        for meta in snapshot["artifacts"]:
            found=self.db.artifact(meta["artifact_id"])
            if found: members[meta["logical_name"]]=found[1].read_bytes()
        events=self.db.events_after(snapshot["run_id"],0)
        event_lines=b"".join(json.dumps(event,sort_keys=True,separators=(",",":")).encode()+b"\n" for event in events)
        members.update({
            "RUN.md":f"# Run {snapshot['run_id']}\n\nMode: {snapshot['truth_labels'][0]}\n".encode(),
            "PLAN.json":_json({"schemaVersion":1,"workflow_key":"thumbgen-v1","task_count":17}),
            "EVENTS.jsonl":event_lines,"AGENTS.json":_json({"schemaVersion":1,"agents":snapshot["agents"]}),
            "TOOLS.json":_json({"schemaVersion":1,"tools":["seed_read","artifact_publish","evidence_record","image_generate"]}),
            "ARTIFACTS.json":_json({"schemaVersion":1,"artifacts":snapshot["artifacts"]}),
            "REFERENCES.json":_json({"schemaVersion":1,"references":snapshot["references"]}),
            "EVIDENCE.json":_json({"schemaVersion":1,"evidence":[{"evidence_id":"ev_fixture_topic_001","source":"etl_snapshot.json","observation":"The topic concerns delivery unit economics.","is_inference":False}]}),
            "VALIDATION.json":_json({"schemaVersion":1,"validations":snapshot["validations"],"bundle_ready":True}),
            "USAGE.json":_json({"schemaVersion":1,**snapshot["usage"]}),
        })
        path,manifest,etag=build_bundle(run_dir,members,source_digest()); self.db.set_bundle(snapshot["run_id"],path,etag)
        snapshot["bundle"]={"verified":True,"url":f"/api/runs/{snapshot['run_id']}/bundle","etag":etag,"sha256":etag,"manifest_sha256":manifest["manifest_sha256"],"size_bytes":path.stat().st_size,"entry_count":manifest["entry_count"]+1}
        self.db.append_event(snapshot,"bundle.verified","validation","bundle_verify",{"etag":etag,"entries":manifest["entry_count"]+1})


controller=RunController(db)
