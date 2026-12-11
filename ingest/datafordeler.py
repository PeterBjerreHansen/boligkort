"""Minimal client for Datafordeleren's GraphQL services (graphql.datafordeler.dk).

- Reads the API key from the environment or the project's .env (DATAFORDELER_API_KEY).
- Pages through results with `first` / `after` cursors.
- Retries on rate limits and server errors with exponential backoff.
- Never prints or logs the key: it is masked out of every error message.

Personal API keys expire after 14 days; a 401 with errorCode DAF-AUTH-0005 usually means
the key is new (allow ~15 minutes), expired, or mistyped.
"""
import http.client
import json
import os
import time
import urllib.error
import urllib.request

BASE = "https://graphql.datafordeler.dk"


class DatafordelerError(RuntimeError):
    pass


def load_api_key(env_file=".env"):
    key = os.environ.get("DATAFORDELER_API_KEY")
    if not key and os.path.exists(env_file):
        for line in open(env_file, encoding="utf-8"):
            if line.startswith("DATAFORDELER_API_KEY="):
                key = line.split("=", 1)[1].strip()
    if not key:
        raise DatafordelerError("DATAFORDELER_API_KEY not set (environment or .env)")
    return key


class Client:
    def __init__(self, register, version, api_key=None, timeout=120):
        self.url = f"{BASE}/{register}/{version}"
        self.key = api_key or load_api_key()
        self.timeout = timeout

    def _mask(self, text):
        return text.replace(self.key, "[API-KEY]")

    def query(self, query, retries=6):
        data = json.dumps({"query": query}).encode()
        for attempt in range(retries):
            req = urllib.request.Request(f"{self.url}?apiKey={self.key}", data=data,
                                         headers={"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    body = json.loads(r.read().decode())
            except urllib.error.HTTPError as e:
                msg = self._mask(e.read().decode(errors="replace"))[:500]
                if e.code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                    time.sleep(2 ** attempt * 2)
                    continue
                raise DatafordelerError(f"HTTP {e.code} from {self.url}: {msg}") from None
            except (urllib.error.URLError, TimeoutError, ConnectionError, http.client.HTTPException,
                    json.JSONDecodeError) as e:
                # Includes responses cut off mid-stream (IncompleteRead), which the service
                # produces now and then under load.
                if attempt < retries - 1:
                    time.sleep(2 ** attempt * 2)
                    continue
                raise DatafordelerError(f"network error calling {self.url}: {self._mask(str(e))}") from None
            if body.get("errors"):
                raise DatafordelerError(self._mask(json.dumps(body["errors"], ensure_ascii=False))[:800])
            return body["data"]

    def paginate(self, entity, fields, where, at_time=None, page_size=1000):
        """Yield every node of `entity` matching `where`.

        Bitemporal registers (BBR, DAR) need `at_time` (ISO timestamp) and return the data as it
        was then. Registers without bitemporality (VUR) reject those arguments: pass at_time=None.
        """
        after = None
        when = f', virkningstid: "{at_time}", registreringstid: "{at_time}"' if at_time else ""
        while True:
            cursor = f', after: "{after}"' if after else ""
            q = (f'{{ {entity}(first: {page_size}{cursor}{when}, where: {where}) '
                 f'{{ pageInfo {{ hasNextPage endCursor }} nodes {{ {fields} }} }} }}')
            page = self.query(q)[entity]
            yield from page["nodes"]
            if not page["pageInfo"]["hasNextPage"]:
                return
            after = page["pageInfo"]["endCursor"]
