"""Loopback stand-in for GitHub Releases during UAT. uat_site.py FOLDER PORT

FOLDER/releases.json answers the API call. Other paths are files below FOLDER.
"""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import sys


class Handler(SimpleHTTPRequestHandler):
    def translate_path(self, path):
        return super().translate_path('/releases.json' if path.startswith('/repos/') else path)


if __name__ == '__main__':
    ThreadingHTTPServer(('127.0.0.1', int(sys.argv[2])), partial(Handler, directory=sys.argv[1])).serve_forever()
