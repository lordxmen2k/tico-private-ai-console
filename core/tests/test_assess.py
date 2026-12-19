# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
import copy

from tico_console.assess import assess


def gpu(vram_mb):
    return {
        "name": "RenderGPU RX 4070 SUPER",
        "vram_mb": vram_mb,
        "vram_gb": round(vram_mb / 1024, 1),
        "driver": "32.0.16.1060",
    }


def make_machine(gpus=(), ram_gb=64.0, disks=(), supported=True):
    return {
        "supported": supported,
        "memory_gb": ram_gb,
        "gpus": list(gpus),
        "disks": list(disks),
    }


# --------------------------------------------------------------------------- #
# Verdict tiers
# --------------------------------------------------------------------------- #

def test_large_tier_at_24gb():
    result = assess(make_machine([gpu(24576)]))
    assert result["verdict"] == "ready"
    assert result["label"] == "READY"
    assert result["tier"] == "large"
    assert result["badge_class"] == "ok"
    assert "14B–32B" in result["headline"]


def test_large_tier_boundary_is_inclusive():
    assert assess(make_machine([gpu(16000)]))["tier"] == "large"
    assert assess(make_machine([gpu(15999)]))["tier"] == "medium"


def test_medium_tier_on_the_12gb_dev_box():
    result = assess(make_machine([gpu(12282)]))
    assert result["verdict"] == "ready"
    assert result["tier"] == "medium"
    assert "7B–14B" in result["headline"]
    assert result["tiles"][0] == {"value": "12 GB", "label": "GPU memory"}
    assert result["tiles"][1] == {"value": "64 GB", "label": "System RAM"}


def test_medium_tier_boundary():
    assert assess(make_machine([gpu(10000)]))["tier"] == "medium"
    assert assess(make_machine([gpu(9999)]))["tier"] == "small"


def test_small_tier_boundary():
    result = assess(make_machine([gpu(6000)]))
    assert result["verdict"] == "ready"
    assert result["tier"] == "small"
    assert "4B–8B" in result["headline"]
    assert assess(make_machine([gpu(5999)]))["verdict"] == "partial"


def test_small_gpu_partial_tier():
    result = assess(make_machine([gpu(4096)]))
    assert result["verdict"] == "partial"
    assert result["label"] == "PARTIAL"
    assert result["tier"] == "small_gpu"
    assert result["badge_class"] == "warn"


def test_cpu_only_needs_16gb_of_ram():
    result = assess(make_machine([], ram_gb=32.0))
    assert result["verdict"] == "partial"
    assert result["tier"] == "cpu"
    assert "No usable GPU" in result["headline"]
    assert result["tiles"][0] == {"value": "none", "label": "GPU memory"}


def test_tiny_gpu_with_enough_ram_falls_back_to_cpu_tier():
    result = assess(make_machine([gpu(2048)], ram_gb=32.0))
    assert result["verdict"] == "partial"
    assert result["tier"] == "cpu"


def test_not_ready_when_no_gpu_and_little_ram():
    result = assess(make_machine([], ram_gb=8.0))
    assert result["verdict"] == "not_ready"
    assert result["label"] == "NOT READY"
    assert result["tier"] == "not_ready"
    assert result["badge_class"] == "bad"
    assert result["lines"] == [
        {"key": "Minimum", "value": "GPU with 6 GB+ VRAM, or 16 GB+ of system memory"}
    ]


def test_not_ready_when_gpu_and_ram_both_small():
    result = assess(make_machine([gpu(2048)], ram_gb=8.0))
    assert result["verdict"] == "not_ready"


def test_unsupported_os():
    result = assess(make_machine([gpu(24576)], supported=False))
    assert result["verdict"] == "unsupported"
    assert result["label"] == "UNSUPPORTED"
    assert result["badge_class"] == "muted"
    assert result["lines"] == []


def test_copy_names_are_synthetic():
    everything = []
    for machine in (
        make_machine([gpu(24576)]), make_machine([gpu(12282)]), make_machine([gpu(4096)]),
        make_machine([], ram_gb=32.0), make_machine([], ram_gb=8.0),
        make_machine([gpu(24576)], supported=False),
    ):
        result = assess(machine)
        everything.append(result["headline"])
        everything.extend(line["value"] for line in result["lines"])
    joined = " ".join(everything)
    assert "FineTuneKit Studio" in joined
    assert "Contoso OS" in joined and "OpenOS" in joined
    assert "GPU" in joined


# --------------------------------------------------------------------------- #
# Tiles and facts
# --------------------------------------------------------------------------- #

def test_tiles_pick_the_disk_with_the_most_free_space():
    result = assess(make_machine(
        [gpu(12282)],
        disks=[
            {"mount": "C:\\", "free_gb": 100.0, "total_gb": 500.0},
            {"mount": "D:\\", "free_gb": 2000.4, "total_gb": 4000.0},
            {"mount": "E:\\", "free_gb": 900.0, "total_gb": 1000.0},
        ],
    ))
    assert result["tiles"][2] == {"value": "2,000 GB", "label": "Free disk on D:"}


def test_tiles_without_disks_or_gpu():
    result = assess(make_machine([], ram_gb=0.0))
    assert result["tiles"] == [
        {"value": "none", "label": "GPU memory"},
        {"value": "—", "label": "System RAM"},
        {"value": "—", "label": "Free disk"},
    ]


def test_ram_tile_rounds_to_whole_gb():
    result = assess(make_machine([gpu(12282)], ram_gb=63.7))
    assert result["tiles"][1]["value"] == "64 GB"


def test_largest_gpu_is_used_when_several_are_present():
    result = assess(make_machine([gpu(12282), gpu(24576)]))
    assert result["tier"] == "large"
    assert result["tiles"][0]["value"] == "24 GB"


def test_assessment_is_labelled_as_an_estimate():
    result = assess(make_machine([gpu(12282)]))
    assert result["measured"] is False
    assert "not a measurement" in result["basis"]
    assert all({"key", "value"} == set(line) for line in result["lines"])


def test_assess_does_not_mutate_its_input():
    machine = make_machine([gpu(12282)], disks=[{"mount": "D:\\", "free_gb": 2000.0, "total_gb": 4000.0}])
    snapshot = copy.deepcopy(machine)
    assess(machine)
    assert machine == snapshot


def test_assess_survives_empty_input():
    result = assess({})
    assert result["verdict"] == "unsupported"
    assert result["label"] == "UNSUPPORTED"
