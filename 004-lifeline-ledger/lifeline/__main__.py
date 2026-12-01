"""Capture public evidence, build a versioned warehouse, and serve its review desk."""
import argparse, csv, functools, gzip, http.server, json, os, shutil
from pathlib import Path
from .sources import capture

ROOT=Path(__file__).resolve().parent.parent

def safe_cell(value):
    value=str(value if value is not None else '')
    return "'"+value if value.lstrip().startswith(('=','+','-','@')) or value.startswith(('\t','\r','\n')) else value

def publish(bundle, database, output, as_of=None):
    from .pipeline import build
    snapshot=build(bundle,str(database),as_of=as_of)
    output=Path(output); output.mkdir(parents=True,exist_ok=True)
    for source in (ROOT/'web').iterdir():
        if source.is_file(): shutil.copy2(source,output/source.name)
        elif source.is_dir(): shutil.copytree(source,output/source.name,dirs_exist_ok=True)
    temp=output/'snapshot.tmp'
    temp.write_text(json.dumps(snapshot,separators=(',',':'),ensure_ascii=True))
    os.replace(temp,output/'snapshot.json')
    with (output/'verification-queue.csv').open('w',newline='') as stream:
        writer=csv.writer(stream)
        writer.writerow(['retailer_id','name','address','city','priority','operating_status','hazards','match_basis','official_sources','snapshot_as_of'])
        for f in snapshot['facilities']:
            if f['exposures']:
                writer.writerow([safe_cell(v) for v in [f['id'],f['name'],f['address'],f['city'],f['priority'],'Unverified',
                    '; '.join(sorted({e['event'] for e in f['exposures']})),
                    '; '.join(sorted({e['match_basis'] for e in f['exposures']})),
                    '; '.join(sorted({e['source_url'] for e in f['exposures']})),snapshot['as_of']]])
    print(json.dumps({'run_id':snapshot['run_id'],'scope':snapshot['scope'],'as_of':snapshot['as_of'],'metrics':snapshot['metrics'],'output':str(output)},indent=2))
    return snapshot

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    commands=parser.add_subparsers(dest='command',required=True)
    for name in ('capture','refresh'):
        p=commands.add_parser(name,help='Fetch official NWS/USDA evidence'+(' and build dashboard' if name=='refresh' else ''))
        p.add_argument('--state',default='CA'); p.add_argument('--county',default='SAN DIEGO')
        p.add_argument('--data',type=Path,default=ROOT/'data')
        if name=='refresh':
            p.add_argument('--db',type=Path,default=ROOT/'data'/'ledger.duckdb'); p.add_argument('--output',type=Path,default=ROOT/'dist')
    p=commands.add_parser('build',help='Replay an existing capture without network')
    p.add_argument('--input',type=Path,default=ROOT/'data'/'capture.json')
    p.add_argument('--db',type=Path,default=ROOT/'data'/'ledger.duckdb'); p.add_argument('--output',type=Path,default=ROOT/'dist'); p.add_argument('--as-of')
    p=commands.add_parser('demo',help='Build a clearly labeled deterministic synthetic test scenario offline')
    p.add_argument('--db',type=Path,default=ROOT/'data'/'demo.duckdb'); p.add_argument('--output',type=Path,default=ROOT/'demo-dist')
    p=commands.add_parser('serve',help='Serve a built dashboard on this computer')
    p.add_argument('--port',type=int,default=8786); p.add_argument('--directory',type=Path,default=ROOT/'dist')
    args=parser.parse_args()
    if args.command=='serve':
        handler=functools.partial(http.server.SimpleHTTPRequestHandler,directory=str(args.directory))
        print(f'Local preview: http://127.0.0.1:{args.port}',flush=True)
        http.server.ThreadingHTTPServer(('127.0.0.1',args.port),handler).serve_forever()
        return
    if args.command in ('capture','refresh'):
        bundle=capture(args.data,args.state.upper(),args.county or None)
        if args.command=='capture':
            print(json.dumps({'captured_at':bundle['captured_at'],'sources':bundle['sources'],'zone_errors':len(bundle['zone_errors'])},indent=2)); return
    else:
        path=ROOT/'fixtures'/'demo_bundle.json' if args.command=='demo' else args.input
        bundle=json.loads(gzip.decompress(path.read_bytes()) if path.suffix == '.gz' else path.read_text())
    args.db.parent.mkdir(parents=True,exist_ok=True)
    publish(bundle,args.db,args.output,getattr(args,'as_of',None))

if __name__=='__main__': main()
