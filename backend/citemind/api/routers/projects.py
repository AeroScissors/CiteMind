from __future__ import annotations

from urllib.parse import urlsplit

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ...config import get_settings
from ...crawler.crawler import start_page
from ...db import get_db
from ...models import AgentRun, Brand, Project
from ...security.ssrf import UnsafeURLError, validate_url
from .. import serializers as S
from ..deps import project_or_404
from ..schemas import ProjectCreate, ProjectUpdate
from .runs import start_run

router = APIRouter(prefix="/projects", tags=["projects"])


def _check_url(url: str) -> str:
    if "://" not in url:
        url = "https://" + url
    try:
        validate_url(url, get_settings().allow_hosts)
    except UnsafeURLError as exc:
        raise HTTPException(status_code=422, detail=f"website URL rejected: {exc}") from exc
    return start_page(url)  # keeps a path such as /team/about/: the crawl starts there


def _apply(p: Project, body: ProjectCreate | ProjectUpdate) -> None:
    s = dict(p.settings or {})
    for key in ("brand_name", "aliases", "category", "location"):
        val = getattr(body, key, None)
        if val is not None:
            s[key] = [a.strip() for a in val if a.strip()] if key == "aliases" else val.strip()
    if body.competitors is not None:
        s["competitors"] = [c.model_dump() for c in body.competitors]
    if body.budget is not None:
        s["budget"] = {**s.get("budget", {}), **body.budget.as_dict()}
    monitoring = getattr(body, "monitoring", None)
    if monitoring is not None:
        s["monitoring"] = monitoring.model_dump(exclude_none=True)
    p.settings = s
    if body.business_description is not None:
        p.business_description = body.business_description
    if body.confirm_authorised is not None:
        host = (urlsplit(p.website_url).hostname or "").lower()
        p.authorised_domains = [host] if body.confirm_authorised else []


@router.get("")
def list_projects(db: Session = Depends(get_db)):
    projects = db.scalars(select(Project).order_by(Project.created_at.desc())).all()
    out = []
    for p in projects:
        last = db.scalar(select(AgentRun).where(AgentRun.project_id == p.id).order_by(AgentRun.created_at.desc()).limit(1))
        d = S.project(p)
        d["last_run"] = S.run(last, with_steps=False) if last else None
        out.append(d)
    return out


@router.post("", status_code=201)
def create_project(body: ProjectCreate, background: BackgroundTasks, db: Session = Depends(get_db)):
    root = _check_url(body.website_url)
    if body.start_audit and not body.confirm_authorised:
        raise HTTPException(status_code=422, detail="confirm you are authorised to crawl this site before starting an audit")
    host = urlsplit(root).hostname or ""
    p = Project(name=(body.name or body.brand_name or host).strip(), website_url=root,
                business_description=body.business_description, settings={}, authorised_domains=[])
    db.add(p)
    db.flush()
    _apply(p, body)
    db.commit()
    result = S.project(p)
    if body.start_audit:
        result["run"] = S.run(start_run(db, p, "audit", None, None, background), with_steps=False)
    return result


@router.get("/{project_id}")
def get_project(p: Project = Depends(project_or_404), db: Session = Depends(get_db)):
    d = S.project(p)
    d["brands"] = [S.brand(b) for b in db.scalars(select(Brand).where(Brand.project_id == p.id)).all()]
    d["run_count"] = db.scalar(select(func.count(AgentRun.id)).where(AgentRun.project_id == p.id))
    return d


@router.patch("/{project_id}")
def update_project(body: ProjectUpdate, p: Project = Depends(project_or_404), db: Session = Depends(get_db)):
    if body.name is not None:
        p.name = body.name.strip() or p.name
    _apply(p, body)
    db.commit()
    return S.project(p)


@router.delete("/{project_id}", status_code=204)
def delete_project(p: Project = Depends(project_or_404), db: Session = Depends(get_db)):
    active = db.scalar(select(AgentRun).where(AgentRun.project_id == p.id, AgentRun.status.in_(["queued", "running"])))
    if active:
        raise HTTPException(status_code=409, detail="cancel the active run before deleting the project")
    db.delete(p)
    db.commit()
