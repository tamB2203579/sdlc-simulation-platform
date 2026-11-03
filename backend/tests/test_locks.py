"""Tests for the lock registry keyed by resource ID."""

import threading

from app.utils.locks import KeyedLocks


def test_one_key_always_gets_the_same_lock():
    locks = KeyedLocks(threading.Lock)

    assert locks.get("sim_a") is locks.get("sim_a")


def test_different_keys_get_different_locks():
    locks = KeyedLocks(threading.Lock)

    assert locks.get("sim_a") is not locks.get("sim_b")


def test_concurrent_callers_share_one_lock_for_a_key():
    locks = KeyedLocks(threading.Lock)
    barrier = threading.Barrier(8)
    found = []

    def fetch():
        barrier.wait()
        found.append(locks.get("sim_a"))

    threads = [threading.Thread(target=fetch) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len({id(lock) for lock in found}) == 1
