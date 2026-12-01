"""Validated multi-origin workspace admission descriptors.

This pure planning layer does not provision workspaces. Canonical task authority,
leases, budgets, Guard, persistence and integration remain in AUREN's controller.
"""
from __future__ import annotations
from dataclasses import dataclass
import hashlib, json, re
from typing import Any, Mapping, Sequence
from urllib.parse import urlparse
from .repository_execution_preflight import validate_branch_name

_SHA=re.compile(r"^[0-9a-f]{40}$")
_TOKEN=re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")
_PART=re.compile(r"^[A-Za-z0-9_.-]{1,255}$")
_PULL=re.compile(r"^refs/pull/([1-9][0-9]*)/head$")
_SCP=re.compile(r"^(?:git@)?([A-Za-z0-9.-]+):([^/\s]+/[^/\s]+?)(?:\.git)?$")
def _json(value: Mapping[str,Any])->bytes:
    return json.dumps(dict(value),sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode()
def _text(value:Any,field:str)->str:
    if not isinstance(value,str) or not value.strip(): raise ValueError(f"{field} is required")
    return value.strip()
def repository_identity(value:str)->str:
    text=_text(value,"repository")
    if text.startswith(("https://","ssh://")):
        parsed=urlparse(text)
        if parsed.scheme not in {"https","ssh"} or not parsed.hostname or parsed.query or parsed.fragment: raise ValueError("repository URL must identify a host without query or fragment")
        if parsed.scheme=="https" and (parsed.username or parsed.password): raise ValueError("HTTPS repository URL must not embed credentials")
        if parsed.scheme=="ssh" and (parsed.username not in {None,"git"} or parsed.password): raise ValueError("SSH repository URL must use the git user without password material")
        if parsed.port is not None: raise ValueError("repository URL must not contain a port")
        path=parsed.path.strip("/")
        if path.endswith(".git"): path=path[:-4]
        parts=path.split("/"); host=parsed.hostname.casefold()
    else:
        scp=_SCP.fullmatch(text)
        if scp:
            host,path=scp.group(1).casefold(),scp.group(2)
            if path.endswith(".git"): path=path[:-4]
            parts=path.split("/")
        else:
            parts=text.split("/")
            if len(parts)==3 and "." in parts[0] and _PART.fullmatch(parts[0]):
                host=parts[0].casefold()
                parts=parts[1:]
            else: host="github.com"
    if len(parts)!=2 or any(not _PART.fullmatch(p) or p in {".",".."} for p in parts): raise ValueError("repository must identify exactly owner/repository")
    return f"{host}/{parts[0].casefold()}/{parts[1].casefold()}"
def _path(value:Any)->str:
    p=_text(value,"allowed path").replace("\\","/")
    if p.startswith("/") or re.match(r"^[A-Za-z]:",p) or any(s in {"",".",".."} for s in p.split("/")): raise ValueError("allowed paths must be normalized repository-relative paths")
    if "\x00" in p: raise ValueError("allowed path contains NUL")
    return p

@dataclass(frozen=True,slots=True)
class WorkspaceOrigin:
    repository:str
    source_type:str
    source_ref:str
    source_sha:str
    task_id:str
    credential_scope_id:str
    workspace_host:str
    isolation_adapter:str
    allowed_paths:tuple[str,...]
    parent_task_ids:tuple[str,...]=()
    target_repository:str=""
    target_branch:str=""
    schema_version:str="auren-workspace-origin-v1"
    def __post_init__(self)->None:
        if self.schema_version!="auren-workspace-origin-v1": raise ValueError("unsupported workspace-origin schema version")
        object.__setattr__(self,"repository",repository_identity(self.repository))
        if self.source_type not in {"branch","tag","commit","pull_request","task_branch"}: raise ValueError("unsupported source_type")
        ref=_text(self.source_ref,"source_ref")
        if self.source_type=="commit":
            if not _SHA.fullmatch(ref): raise ValueError("commit source_ref must be a full lowercase SHA")
        elif self.source_type=="pull_request":
            if not _PULL.fullmatch(ref): raise ValueError("pull_request source_ref must be refs/pull/<number>/head")
        else:
            if ref.startswith("refs/heads/"): ref=ref[len("refs/heads/"):]
            validate_branch_name(ref,"source_ref")
        object.__setattr__(self,"source_ref",ref)
        if not isinstance(self.source_sha,str) or not _SHA.fullmatch(self.source_sha): raise ValueError("source_sha must be a full lowercase commit SHA")
        if self.source_type=="commit" and ref!=self.source_sha: raise ValueError("commit source_ref and source_sha must match")
        if not _TOKEN.fullmatch(_text(self.task_id,"task_id")): raise ValueError("task_id must be a bounded identifier")
        cred=_text(self.credential_scope_id,"credential_scope_id")
        if not _TOKEN.fullmatch(cred) or re.search(r"(?:ghp_|github_pat_|bearer\s|password=|token=)",cred,re.I): raise ValueError("credential_scope_id must be a non-secret bounded identifier")
        for field in ("workspace_host","isolation_adapter"):
            if not _TOKEN.fullmatch(_text(getattr(self,field),field)): raise ValueError(f"{field} must be a bounded identifier")
        paths=tuple(sorted({_path(p) for p in self.allowed_paths}))
        if not paths: raise ValueError("allowed_paths must not be empty")
        object.__setattr__(self,"allowed_paths",paths)
        if isinstance(self.parent_task_ids,(str,bytes)): raise ValueError("parent_task_ids must be a sequence")
        parents=tuple(self.parent_task_ids)
        if any(not isinstance(p,str) or not _TOKEN.fullmatch(p) for p in parents): raise ValueError("parent_task_ids must be bounded identifiers")
        if len(set(parents))!=len(parents) or self.task_id in parents: raise ValueError("parent_task_ids must be unique and must not include this task")
        object.__setattr__(self,"parent_task_ids",parents)
        if self.source_type=="task_branch" and not parents: raise ValueError("task_branch origins require a parent task")
        if bool(self.target_repository)!=bool(self.target_branch): raise ValueError("target_repository and target_branch must be supplied together")
        if self.target_repository:
            object.__setattr__(self,"target_repository",repository_identity(self.target_repository))
            object.__setattr__(self,"target_branch",validate_branch_name(self.target_branch,"target_branch"))
    def payload(self)->dict[str,Any]:
        return {"schema_version":self.schema_version,"repository":self.repository,"source_type":self.source_type,"source_ref":self.source_ref,"source_sha":self.source_sha,"task_id":self.task_id,"parent_task_ids":list(self.parent_task_ids),"credential_scope_id":self.credential_scope_id,"workspace_host":self.workspace_host,"isolation_adapter":self.isolation_adapter,"allowed_paths":list(self.allowed_paths),"target_repository":self.target_repository,"target_branch":self.target_branch}
    @property
    def digest(self)->str: return hashlib.sha256(_json(self.payload())).hexdigest()
    @classmethod
    def from_mapping(cls,value:Mapping[str,Any])->"WorkspaceOrigin":
        if not isinstance(value,Mapping): raise TypeError("workspace origin must be a mapping")
        required={"repository","source_type","source_ref","source_sha","task_id","credential_scope_id","workspace_host","isolation_adapter","allowed_paths"}
        allowed=required|{"schema_version","parent_task_ids","target_repository","target_branch"}
        unknown=set(value)-allowed; missing=required-set(value)
        if unknown: raise ValueError("unknown fields: "+", ".join(sorted(unknown)))
        if missing: raise ValueError("missing required fields: "+", ".join(sorted(missing)))
        if isinstance(value["allowed_paths"],(str,bytes)) or not isinstance(value["allowed_paths"],Sequence): raise ValueError("allowed_paths must be a sequence")
        parents=value.get("parent_task_ids",())
        if isinstance(parents,(str,bytes)) or not isinstance(parents,Sequence): raise ValueError("parent_task_ids must be a sequence")
        return cls(repository=value["repository"],source_type=value["source_type"],source_ref=value["source_ref"],source_sha=value["source_sha"],task_id=value["task_id"],credential_scope_id=value["credential_scope_id"],workspace_host=value["workspace_host"],isolation_adapter=value["isolation_adapter"],allowed_paths=tuple(value["allowed_paths"]),parent_task_ids=tuple(parents),target_repository=value.get("target_repository",""),target_branch=value.get("target_branch",""),schema_version=value.get("schema_version","auren-workspace-origin-v1"))

@dataclass(frozen=True,slots=True)
class WorkspaceProvisioningPlan:
    task_id:str
    origin_digest:str
    repository:str
    source_type:str
    source_ref:str
    source_sha:str
    workspace_kind:str
    workspace_host:str
    isolation_adapter:str
    credential_scope_id:str
    allowed_paths:tuple[str,...]
    target_repository:str
    target_branch:str
    idempotency_key:str
    def payload(self)->dict[str,Any]:
        return {"schema_version":"auren-workspace-provisioning-plan-v1","task_id":self.task_id,"origin_digest":self.origin_digest,"repository":self.repository,"source_type":self.source_type,"source_ref":self.source_ref,"source_sha":self.source_sha,"workspace_kind":self.workspace_kind,"workspace_host":self.workspace_host,"isolation_adapter":self.isolation_adapter,"credential_scope_id":self.credential_scope_id,"allowed_paths":list(self.allowed_paths),"target_repository":self.target_repository,"target_branch":self.target_branch,"idempotency_key":self.idempotency_key}
    @property
    def digest(self)->str: return hashlib.sha256(_json(self.payload())).hexdigest()
def plan_workspace_provisioning(origin:WorkspaceOrigin,*,checkout_repository:str)->WorkspaceProvisioningPlan:
    if not isinstance(origin,WorkspaceOrigin): raise TypeError("origin must be a validated WorkspaceOrigin")
    kind="same_repository_worktree" if origin.repository==repository_identity(checkout_repository) else "isolated_clone"
    binding={"task_id":origin.task_id,"origin_digest":origin.digest,"workspace_kind":kind,"workspace_host":origin.workspace_host,"isolation_adapter":origin.isolation_adapter}
    key=hashlib.sha256(_json(binding)).hexdigest()
    return WorkspaceProvisioningPlan(origin.task_id,origin.digest,origin.repository,origin.source_type,origin.source_ref,origin.source_sha,kind,origin.workspace_host,origin.isolation_adapter,origin.credential_scope_id,origin.allowed_paths,origin.target_repository,origin.target_branch,key)
__all__=["WorkspaceOrigin","WorkspaceProvisioningPlan","plan_workspace_provisioning","repository_identity"]
