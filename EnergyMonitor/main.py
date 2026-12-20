"""Запуск на локальном компьютере. Один процесс на одну папку состояния."""
import argparse
from pathlib import Path
import threading
import webbrowser
import uvicorn
from app import create_app
from storage import Store,BASE

def main():
    parser=argparse.ArgumentParser(description='Энергомонитор ЦОД')
    parser.add_argument('--no-browser',action='store_true')
    args=parser.parse_args()
    s=Store(BASE/'state',Path.home()/'.energymonitor-course'/'project.key')
    (BASE/'incoming').mkdir(exist_ok=True)
    try:
        if not args.no_browser:
            threading.Timer(1.5,webbrowser.open,args=['http://127.0.0.1:8765']).start()
        uvicorn.run(create_app(s),host='127.0.0.1',port=8765,workers=1,access_log=False)
    finally:
        s.db.close()

if __name__=='__main__':
    main()
