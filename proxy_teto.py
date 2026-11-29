#!/usr/bin/env python3
"""Proxy local com teto de tokens: repassa /v1/* ao provedor e corta (HTTP 429) quando a soma passa do teto.

Uso: TETO=1800000 ALVO=https://api.miraiapi.com python3 proxy_teto.py 8800
Conta pelo campo usage da resposta (JSON ou SSE); se a resposta não trouxer usage, estima pelo tamanho do pedido / 3.
Grava a soma em teto.json a cada pedido.
"""
import json, os, sys, threading, urllib.request, urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TETO = int(os.environ.get('TETO', '1800000'))
ALVO = os.environ['ALVO'].rstrip('/')
CHAVE = os.environ['MIRAI_KEY']
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36'
trava = threading.Lock()
estado = {'tokens': 0, 'pedidos': 0, 'cortados': 0, 'estimados': 0}


def gravar():
    with open('teto.json', 'w') as f:
        json.dump(estado | {'teto': TETO}, f)


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _fwd(self, metodo):
        n = int(self.headers.get('Content-Length') or 0)
        corpo = self.rfile.read(n) if n else None
        with trava:
            if estado['tokens'] >= TETO:
                estado['cortados'] += 1; gravar()
                msg = json.dumps({'error': {'message': f'token budget exhausted ({estado["tokens"]}/{TETO}); stop and write your notes', 'type': 'budget'}}).encode()
                self.send_response(429); self.send_header('Content-Type', 'application/json'); self.send_header('Content-Length', str(len(msg))); self.end_headers(); self.wfile.write(msg); return
        req = urllib.request.Request(ALVO + self.path, data=corpo, method=metodo, headers={
            'Authorization': f'Bearer {CHAVE}', 'Content-Type': 'application/json', 'User-Agent': UA,
            'Accept': self.headers.get('Accept', '*/*')})
        usados = None
        try:
            r = urllib.request.urlopen(req, timeout=600)
            status = r.status
        except urllib.error.HTTPError as e:
            r = e; status = e.code
        self.send_response(status)
        for k, v in r.headers.items():
            if k.lower() not in ('transfer-encoding', 'content-length', 'connection', 'content-encoding'):
                self.send_header(k, v)
        self.send_header('Connection', 'close')
        self.end_headers()
        resto = b''
        while True:
            pedaco = r.read(8192)
            if not pedaco:
                break
            self.wfile.write(pedaco); self.wfile.flush()
            resto = (resto + pedaco)[-20000:]
            if b'"usage"' in pedaco or b'"usage"' in resto:
                for linha in resto.split(b'\n'):
                    linha = linha.strip()
                    if linha.startswith(b'data:'):
                        linha = linha[5:].strip()
                    if b'"usage"' in linha:
                        try:
                            u = json.loads(linha).get('usage') or {}
                            if u.get('total_tokens'):
                                usados = u['total_tokens']
                        except Exception:
                            pass
        with trava:
            estado['pedidos'] += 1
            if usados is None and corpo:
                usados = len(corpo) // 3; estado['estimados'] += 1
            estado['tokens'] += usados or 0
            gravar()

    def do_POST(self):
        self._fwd('POST')

    def do_GET(self):
        self._fwd('GET')


if __name__ == '__main__':
    gravar()
    ThreadingHTTPServer(('127.0.0.1', int(sys.argv[1])), H).serve_forever()
