from __future__ import annotations

import threading

from workers.promax_worker import PromaxWorker, WorkerConfig


class _Lock:
    path = ""

    def acquire(self, *a, **k):
        return True

    def try_acquire(self, *a, **k):
        return True

    def release(self, *a, **k):
        return None


class _Client:
    def __init__(self, stop, falhas):
        self.stop, self.falhas, self.claims = stop, list(falhas), 0

    def heartbeat(self, **k):
        return None

    def claim(self):
        self.claims += 1
        if self.falhas:
            erro = self.falhas.pop(0)
            if erro == "job":
                return {"job_id": "j1", "lease_token": "t"}
            raise erro
        self.stop.set()
        return None


def _worker(client, stop):
    config = WorkerConfig(api_url="http://x", token="t", worker_id="w", driver_dir=".", python_executable="python",
                          poll_interval_seconds=0.01, backoff_initial_seconds=0.01, backoff_max_seconds=0.02, visual_lock_enabled=False, lease_seconds=1000)
    w = PromaxWorker(config=config, client=client, runner=object(), visual_lock=_Lock(), stop_event=stop)
    w._acquire_visual_lock_for_claim = lambda: True
    w._release_visual_lock = lambda: None
    return w


def test_erro_inesperado_na_fila_nao_derruba_o_worker():
    stop = threading.Event()
    client = _Client(stop, [KeyError("resposta estranha da API")])
    _worker(client, stop).run_forever()
    assert client.claims == 2


def test_erro_inesperado_no_job_nao_derruba_o_worker():
    stop = threading.Event()
    client = _Client(stop, ["job"])
    w = _worker(client, stop)

    def explode(job):
        raise TypeError("falha ao enviar resultado")

    w._run_claimed_job = explode
    w.run_forever()
    assert client.claims == 2
