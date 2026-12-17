"""Run one delivery cycle or continuously. Offline unless explicitly configured."""
import argparse
import os
import sys
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.delivery import configured_worker

if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--data', default=str(Path.home() / '.trugvox'))
    p.add_argument('--once', action='store_true')
    p.add_argument('--kind',choices=['delivery','transcription'],default='delivery')
    args = p.parse_args()
    if os.environ.get('TRUGVOX_MODE', 'offline') != 'online':
        print('DISABLED')
        sys.exit(0)
    if args.kind=='transcription':
        from backend.transcription import configured_transcription
        worker=configured_transcription(Path(args.data)/'trugvox.db')
    else:worker = configured_worker(Path(args.data) / 'trugvox.db')
    try:
        while True:
            state = worker.run_once()
            print(state, flush=True)
            if args.once or state == 'DISABLED':
                break
            time.sleep(2)
    except KeyboardInterrupt:
        pass
    finally:
        if hasattr(worker, 'client'):
            worker.client.close()
