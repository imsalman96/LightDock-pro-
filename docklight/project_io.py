"""Project (.ptp), Script (.pts), and Program Options (.xml) persistence — 100% unlocked."""

from __future__ import annotations

import json
import os
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Optional, Tuple

from .models import (
    CommMode,
    ExpertOptions,
    FlowControl,
    ProgramOptions,
    ProjectConfig,
    ReceiveSequence,
    SendSequence,
    SerialSettings,
)
from .sequence_parser import parse_sequence


def save_project(project: ProjectConfig, file_path: str) -> str:
    p = Path(file_path)
    if p.suffix.lower() not in (".ptp", ".dtp", ".json"):
        p = p.with_suffix(".ptp")
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(project.to_dict(), f, indent=2, ensure_ascii=False)
    return str(p)


def load_project(file_path: str) -> ProjectConfig:
    p = Path(file_path)
    if not p.exists() and not p.suffix:
        p = p.with_suffix(".ptp")
    text = p.read_text(encoding="utf-8", errors="replace").strip()
    if text.startswith("{"):
        data = json.loads(text)
        return ProjectConfig.from_dict(data)
    # Fallback: parse legacy Docklight text .ptp format
    return _parse_legacy_ptp(text)


def _parse_legacy_ptp(text: str) -> ProjectConfig:
    """Best-effort parser for classic Docklight text .ptp files."""
    cfg = ProjectConfig()
    lines = [ln.rstrip("\r\n") for ln in text.splitlines()]
    i = 0
    n = len(lines)
    while i < n:
        ln = lines[i].strip()
        if ln == "COMMMODE":
            i += 1
            if i < n:
                cfg.comm_mode = CommMode.MONITORING if "1" in lines[i] else CommMode.SEND_RECEIVE
        elif ln == "CHANNEL1" and i + 1 < n:
            i += 1
            cfg.channel1 = lines[i].strip()
        elif ln == "CHANNEL2" and i + 1 < n:
            i += 1
            cfg.channel2 = lines[i].strip()
        elif ln == "SEND" and i + 3 < n:
            idx_or_name = lines[i + 1].strip()
            name = lines[i + 2].strip()
            seq_hex = lines[i + 3].strip()
            try:
                toks = parse_sequence(seq_hex, "H")
            except Exception:
                toks = parse_sequence(seq_hex, "A")
            cfg.send_sequences.append(SendSequence(name=name or idx_or_name, tokens=toks))
            i += 3
        elif ln == "RECEIVE" and i + 3 < n:
            idx_or_name = lines[i + 1].strip()
            name = lines[i + 2].strip()
            seq_hex = lines[i + 3].strip()
            try:
                toks = parse_sequence(seq_hex, "H")
            except Exception:
                toks = parse_sequence(seq_hex, "A")
            cfg.receive_sequences.append(ReceiveSequence(name=name or idx_or_name, tokens=toks))
            i += 3
        i += 1
    return cfg


def import_sequences_from_project(target: ProjectConfig, source_path: str) -> Tuple[int, int]:
    """Import all Send and Receive sequences from another .ptp project."""
    src = load_project(source_path)
    target.send_sequences.extend(src.send_sequences)
    target.receive_sequences.extend(src.receive_sequences)
    return len(src.send_sequences), len(src.receive_sequences)


def find_paired_auto_script(project_path: str) -> Optional[str]:
    """Manual 5.7: myproject.ptp <-> myproject_auto.pts."""
    p = Path(project_path)
    auto_pts = p.with_name(f"{p.stem}_auto.pts")
    if auto_pts.exists():
        return str(auto_pts)
    return None


def find_paired_project_for_script(script_path: str) -> Optional[str]:
    """Manual 5.7: myproject_auto.pts -> myproject.ptp."""
    p = Path(script_path)
    if p.stem.lower().endswith("_auto"):
        proj_ptp = p.with_name(f"{p.stem[:-5]}.ptp")
        if proj_ptp.exists():
            return str(proj_ptp)
    return None


def save_script(code: str, file_path: str) -> str:
    p = Path(file_path)
    if p.suffix.lower() not in (".pts", ".vbs", ".py"):
        p = p.with_suffix(".pts")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(code, encoding="utf-8")
    return str(p)


def load_script(file_path: str) -> str:
    p = Path(file_path)
    if not p.exists() and not p.suffix:
        p = p.with_suffix(".pts")
    return p.read_text(encoding="utf-8", errors="replace")


def save_program_options(options: ProgramOptions, file_path: str) -> str:
    p = Path(file_path)
    if p.suffix.lower() != ".xml":
        p = p.with_suffix(".xml")
    p.parent.mkdir(parents=True, exist_ok=True)
    root = ET.Element("DocklightProgramOptions")
    json_el = ET.SubElement(root, "OptionsJson")
    json_el.text = json.dumps(options.to_dict(), indent=2)
    tree = ET.ElementTree(root)
    tree.write(str(p), encoding="utf-8", xml_declaration=True)
    return str(p)


def load_program_options(file_path: str) -> ProgramOptions:
    p = Path(file_path)
    if not p.exists() and not p.suffix:
        p = p.with_suffix(".xml")
    tree = ET.parse(str(p))
    root = tree.getroot()
    json_el = root.find("OptionsJson")
    if json_el is not None and json_el.text:
        return ProgramOptions.from_dict(json.loads(json_el.text))
    return ProgramOptions()
