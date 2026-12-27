import os
import re
import time
import math
import time as _bridge_time
import requests as _raw_requests


class _ResilientBridgeRequests:
    """Recycle les sockets Keep-Alive inactifs et reessaie les coupures / reponses vides Passenger."""

    def __init__(self):
        self._sess = _raw_requests.Session()
        self._last_used = 0.0
        self.headers = {}

    def _reset(self):
        try:
            self._sess.close()
        except Exception:
            pass
        self._sess = _raw_requests.Session()
        self._last_used = 0.0

    def Session(self):
        return _ResilientBridgeRequests()

    def close(self):
        self._reset()

    def request(self, method, url, **kwargs):
        max_attempts = 5
        timeout = kwargs.pop("timeout", 55)
        eff_timeout = (15, timeout) if isinstance(timeout, (int, float)) else timeout
        call_headers = dict(self.headers)
        if kwargs.get("headers"):
            call_headers.update(kwargs["headers"])
        last_err = None

        for attempt in range(1, max_attempts + 1):
            if self._last_used and (_bridge_time.monotonic() - self._last_used) > 3.0:
                self._reset()
            req_headers = dict(call_headers)
            if attempt > 1:
                req_headers["Connection"] = "close"
            kwargs["headers"] = req_headers
            try:
                resp = self._sess.request(method, url, timeout=eff_timeout, **kwargs)
                self._last_used = _bridge_time.monotonic()
                ctype = resp.headers.get("Content-Type", "").lower()
                body_stripped = (resp.text or "").strip()
                is_non_json_bridge = (
                    "/api/db/" in str(url)
                    and (not body_stripped or ("application/json" not in ctype and body_stripped.startswith("<")))
                )
                is_transient_http = resp.status_code in (408, 429, 502, 503, 504)
                if (is_transient_http or is_non_json_bridge) and attempt < max_attempts:
                    wait_s = min(15.0, 1.5 * (2 ** (attempt - 1)))
                    print(f"  [BRIDGE-RETRY {attempt}/{max_attempts}] HTTP {resp.status_code} -> pause {wait_s:.1f}s")
                    self._reset()
                    _bridge_time.sleep(wait_s)
                    continue
                return resp
            except (
                _raw_requests.exceptions.ConnectionError,
                _raw_requests.exceptions.Timeout,
                _raw_requests.exceptions.ChunkedEncodingError,
            ) as exc:
                last_err = exc
                self._reset()
                if attempt >= max_attempts:
                    raise
                wait_s = min(15.0, 1.5 * (2 ** (attempt - 1)))
                print(f"  [BRIDGE-RETRY {attempt}/{max_attempts}] {type(exc).__name__} -> reconnexion dans {wait_s:.1f}s")
                _bridge_time.sleep(wait_s)
        raise last_err

    def get(self, url, **kwargs):
        return self.request("GET", url, **kwargs)

    def post(self, url, **kwargs):
        return self.request("POST", url, **kwargs)

    def __getattr__(self, name):
        return getattr(_raw_requests, name)


requests = _ResilientBridgeRequests()
import pandas as pd


def _clean_value(v):
    if v is None:
        return None
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return None
    try:
        if pd.isna(v):
            return None
    except Exception:
        pass
    if hasattr(v, "item"):
        try:
            return v.item()
        except Exception:
            pass
    if hasattr(v, "isoformat"):
        try:
            return v.isoformat()
        except Exception:
            pass
    return v


def _translate_bq_to_pg(sql: str) -> str:
    # `seo-data-hub-cme.schema.table` -> "schema"."table"
    sql = re.sub(
        r"`[^`.]+\.([^`.]+)\.([^`.]+)`",
        r'"\1"."\2"',
        sql,
    )
    # `schema.table` -> "schema"."table"
    sql = re.sub(
        r"`([^`.]+)\.([^`.]+)`",
        r'"\1"."\2"',
        sql,
    )
    sql = re.sub(r"\bIFNULL\s*\(", "COALESCE(", sql, flags=re.IGNORECASE)
    sql = re.sub(r"\bCURRENT_TIMESTAMP\s*\(\s*\)", "CURRENT_TIMESTAMP", sql, flags=re.IGNORECASE)
    sql = re.sub(r"\bCURRENT_DATE\s*\(\s*\)", "CURRENT_DATE", sql, flags=re.IGNORECASE)
    sql = re.sub(r"\bSAFE_CAST\s*\(", "CAST(", sql, flags=re.IGNORECASE)
    return sql


class _QueryResult:
    def __init__(self, rows=None, columns=None, rowcount=0):
        self._rows = rows or []
        self._columns = columns or []
        self.rowcount = rowcount

    def to_dataframe(self):
        if self._rows:
            return pd.DataFrame(self._rows)
        return pd.DataFrame(columns=self._columns)

    def result(self):
        return self._rows


class CMEBridgeClient:
    """Remplacement direct de google.cloud.bigquery.Client via la passerelle HTTPS cPanel."""

    def __init__(self, base_url=None, token=None, timeout=60):
        self.base_url = (
            base_url
            or os.environ.get("CME_DB_API_URL")
            or "https://api-cme.comprendre-mon-energie.fr"
        ).rstrip("/")
        self.token = token or os.environ.get("CME_DB_API_TOKEN", "")
        self.timeout = timeout
        if not self.token:
            raise RuntimeError("Variable d'environnement CME_DB_API_TOKEN manquante.")

    def _post(self, path, payload):
        url = f"{self.base_url}{path}"
        headers = {
            "X-CME-Token": self.token,
            "Content-Type": "application/json",
        }
        last_err = None
        for attempt in range(3):
            try:
                r = requests.post(url, headers=headers, json=payload, timeout=self.timeout)
                if r.status_code >= 500 and attempt < 2:
                    time.sleep(2 * (attempt + 1))
                    continue
                try:
                    data = r.json()
                except ValueError:
                    snip = r.text.strip().replace("\n", " ")[:220]
                    raise RuntimeError(f"HTTP {r.status_code} ({path}) reponse non-JSON: {snip}")
                if r.status_code != 200 or data.get("status") != "ok":
                    raise RuntimeError(f"HTTP {r.status_code} ({path}): {data.get('detail', r.text[:300])}")
                return data
            except Exception as e:
                last_err = e
                if attempt < 2:
                    time.sleep(2 * (attempt + 1))
        raise RuntimeError(f"Echec appel passerelle {path}: {last_err}")

    def _split_table_id(self, table_id: str):
        parts = table_id.replace("`", "").replace('"', "").split(".")
        if len(parts) == 3:
            return parts[1], parts[2]
        if len(parts) == 2:
            return parts[0], parts[1]
        raise ValueError(f"table_id invalide : {table_id}")

    def get_table(self, table_id: str):
        schema, table = self._split_table_id(table_id)
        self.query(f'SELECT 1 FROM "{schema}"."{table}" LIMIT 0;')
        return True

    def query(self, sql: str, params=None, job_config=None):
        pg_sql = _translate_bq_to_pg(sql)
        payload = {"sql": pg_sql}
        if params is not None:
            payload["params"] = params
        data = self._post("/api/db/query", payload)
        return _QueryResult(
            rows=data.get("rows", []),
            columns=data.get("columns", []),
            rowcount=data.get("rowcount", 0),
        )

    def insert_rows_json(self, table_id: str, rows, mode="append"):
        if not rows:
            return []
        schema, table = self._split_table_id(table_id)
        clean_rows = [
            {k: _clean_value(v) for k, v in r.items()}
            for r in rows
        ]
        chunk_size = 500
        for i in range(0, len(clean_rows), chunk_size):
            batch_mode = mode if i == 0 else "append"
            self._post(
                "/api/db/insert",
                {
                    "schema": schema,
                    "table": table,
                    "mode": batch_mode,
                    "rows": clean_rows[i : i + chunk_size],
                },
            )
        return []

    def _resolve_mode(self, write_disposition, kwargs):
        job_cfg = kwargs.get("job_config")
        if job_cfg is not None and getattr(job_cfg, "write_disposition", None):
            write_disposition = job_cfg.write_disposition
        return "truncate" if "TRUNCATE" in str(write_disposition).upper() else "append"

    def load_table_from_dataframe(self, df: pd.DataFrame, table_id: str, write_disposition="WRITE_APPEND", **kwargs):
        mode = self._resolve_mode(write_disposition, kwargs)
        rows = df.to_dict(orient="records") if df is not None and not df.empty else []
        self.insert_rows_json(table_id, rows, mode=mode)
        return _QueryResult(rowcount=len(rows))

    def load_table_from_json(self, rows, table_id: str, write_disposition="WRITE_APPEND", **kwargs):
        mode = self._resolve_mode(write_disposition, kwargs)
        self.insert_rows_json(table_id, rows, mode=mode)
        return _QueryResult(rowcount=len(rows or []))
