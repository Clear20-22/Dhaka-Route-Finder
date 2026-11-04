import os
import subprocess
import uvicorn
import webbrowser
import threading
import time
import sys

def free_port(port: int = 8000):
    """Automatically frees the port if an old background instance is running."""
    try:
        res = subprocess.run(["lsof", "-ti", f":{port}"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        pids = res.stdout.strip().split()
        cur_pid = str(os.getpid())
        for pid in pids:
            if pid and pid != cur_pid:
                print(f"[!] Port {port} was occupied by old process ({pid}). Auto-terminating to prevent bind error...")
                subprocess.run(["kill", "-9", pid], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(0.4)
    except Exception:
        pass

def open_browser():
    time.sleep(1.2)
    url = "http://localhost:8000"
    print(f"\n[+] Opening Dhaka AI Smart Router in browser: {url}")
    print("[+] Interactive Swagger API documentation: http://localhost:8000/docs\n")
    try:
        webbrowser.open(url)
    except Exception:
        pass

if __name__ == "__main__":
    print("=" * 65)
    print(" 🚗 DHAKA AI SMART ROUTER & INCIDENT SIMULATOR (FASTAPI)")
    print("=" * 65)
    print(" [✓] Backend: Python (FastAPI + Uvicorn)")
    print(" [✓] Algorithms: BFS, DFS, Dijkstra, GBFS, A*, Bidirectional, IDS (Iterative Deepening)")
    print(" [✓] Road graph: real OpenStreetMap network of Dhaka (~40k intersections)")
    print(" [✓] Frontend: Leaflet map - click to set Start/Destination, right-click a road to block it")
    print("=" * 65)
    
    # Auto-release port 8000 to prevent Errno 48
    free_port(8000)

    threading.Thread(target=open_browser, daemon=True).start()
    uvicorn.run("backend.main:app", host="127.0.0.1", port=8000, log_level="info")
