"""Restore the included public-data snapshot without replacing existing analysis."""
import argparse,json,re,shutil
from pathlib import Path

def restore(destination):
 root=Path(__file__).resolve().parent;source=root/'datasets/current';destination=Path(destination)
 latest=destination/'corporate/latest.json'
 if latest.exists():return False
 report=json.loads((source/'02-full-analysis.json').read_text('utf-8'));job=report['job_id']
 if not re.fullmatch('[a-f0-9]{32}',job):raise ValueError('Invalid snapshot identifier')
 latest.parent.mkdir(parents=True,exist_ok=True)
 body=json.dumps(report,ensure_ascii=False,indent=2)
 (latest.parent/(job+'.json')).write_text(body,'utf-8');shutil.copy2(source/'01-product-top10.pdf',latest.parent/(job+'.pdf'))
 for file in (source/'pipelines').glob('*.json'):
  artifact=json.loads(file.read_text('utf-8'));ident=artifact['id']
  if not re.fullmatch('[a-f0-9]{32}',ident):raise ValueError('Invalid pipeline identifier')
  target=destination/'pipelines';target.mkdir(parents=True,exist_ok=True);shutil.copy2(file,target/(ident+'.json'))
 latest.write_text(body,'utf-8');return True

if __name__=='__main__':
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--state',default=str(Path(__file__).resolve().parent/'state'));args=parser.parse_args()
 print('Snapshot restored' if restore(args.state) else 'Existing state preserved')
