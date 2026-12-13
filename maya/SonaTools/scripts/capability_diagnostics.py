"""Script Editor用の任意Capability診断。UI/ネットワーク/Scene変更なし。"""
import json
from pathlib import Path
from .capability_discovery import discover

def default_modules_root():
    here=Path(__file__).resolve()
    if here.parent.name=='scripts':return here.parents[2]
    return here.parents[1]

def validate_installation(modules_root=None):
    result=discover(modules_root or default_modules_root())
    return {'products':result['products'],
            'capabilities':[{'id':b['definition'].name,'version':b['definition'].version,
                'risk':list(b['definition'].risks),'product':b['product']} for b in result['bindings']]}

def print_available_capabilities(modules_root=None):
    result=validate_installation(modules_root)
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return result
