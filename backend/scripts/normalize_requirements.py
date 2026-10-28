"""Normalize meeting threads of a finished simulation into canonical requirements."""

import argparse
import os
import sys

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.config import Config
from app.models.simulation_model import SimulationManager
from app.services.meeting.run_state import RunStore
from app.services.requirements import RequirementNormalizer
from app.utils.llm_client import LLMClient


def main() -> int:
    parser = argparse.ArgumentParser(description="Normalize meeting threads into canonical requirements.")
    parser.add_argument("--simulation-id", required=True, help="ID of the finished simulation (e.g., sim_xxxxxxxxxxxx)")
    args = parser.parse_args()

    sim_id = args.simulation_id
    sim = SimulationManager.get_simulation(sim_id)
    if sim is None:
        print(f"Error: Simulation {sim_id} not found.")
        return 1

    sim_dir = SimulationManager.sim_dir(sim_id)
    store = RunStore(sim_dir)

    print(f"[*] Normalizing requirements for simulation: {sim_id} (project: {sim.project_id})...")
    llm_client = LLMClient()
    zep_client = None
    graph_id = sim.graph_id
    if graph_id and Config.ZEP_API_KEY:
        try:
            from app.utils.zep_client import get_zep_client
            zep_client = get_zep_client()
        except Exception as exc:
            print(f"[!] Warning: Could not initialize Zep client ({exc}); skipping graph links.")

    normalizer = RequirementNormalizer(llm_client, zep_client=zep_client, graph_id=graph_id)
    req_set = normalizer.normalize(sim_id)

    # Save to requirements.json
    store.save_requirements(req_set.to_dict())
    print(f"[+] Saved canonical requirement set to: {store.requirements_path}")
    print("\n--- Normalization Summary ---")
    print(f"Total Canonical Items: {len(req_set.items)}")
    print(f"Total Threads:        {len(req_set.threads)}")
    print(f"Open Items (TBD/TBR): {len(req_set.open_items)}")
    print(f"Fallbacks Triggered:  {req_set.stats.get('fallbacks', 0)}")
    print(f"Glossary Entities:    {len(req_set.project.glossary)}")

    print("\n--- Threads & Items ---")
    for t in req_set.threads:
        print(f"[{t.thread_id}] ({t.priority.upper()}) {t.title} -> {len(t.item_ids)} items (status: {t.status}, norm: {t.normalization})")
        for item in req_set.items:
            if item.thread_id == t.thread_id:
                print(f"    * {item.id} [{item.kind} | {item.verification_method}]: {item.statement[:80]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
