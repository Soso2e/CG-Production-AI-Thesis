"""Skillは手順だけ。実行・Policy・Registryは保持しない。"""
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parent/'skills'

def load_skill(name):
    if name not in ('asset_checker','lod_assistant'):raise ValueError('unknown skill')
    return json.loads((ROOT/name/'skill.json').read_text(encoding='utf-8'))

def game_check_stages(provider):
    stages=[]
    for name in ('asset_checker','lod_assistant'):
        skill=load_skill(name)
        for capability in skill['capabilities']:
            stages.append({'capability':capability,'available':provider.registry.get(capability) is not None})
    return stages
