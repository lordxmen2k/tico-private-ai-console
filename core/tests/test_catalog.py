# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
import copy

from tico_console import catalog, sample_data


def gpu(vram_mb):
    return {
        "name": "RenderGPU RX 4070 SUPER",
        "vram_mb": vram_mb,
        "vram_gb": round(vram_mb / 1024, 1),
        "driver": "32.0.16.1060",
    }


def machine(vram_mb=12282, ram_gb=63.7, free_gb=5591.5):
    return {
        "hostname": "TEST-BOX",
        "system": "Contoso OS",
        "supported": True,
        "memory_gb": ram_gb,
        "gpus": [gpu(vram_mb)] if vram_mb else [],
        "disks": [{"mount": "D:\\", "free_gb": free_gb, "total_gb": 7451.9}],
    }


def model(model_id):
    return next(m for m in sample_data.MODELS if m["id"] == model_id)


# --------------------------------------------------------------------------- #
# Context + need normalisation
# --------------------------------------------------------------------------- #

def test_clamp_context():
    assert catalog.clamp_context(8000) == 8000
    assert catalog.clamp_context("8000") == 8000
    assert catalog.clamp_context(100) == 2000
    assert catalog.clamp_context(999999) == 32000
    assert catalog.clamp_context("not-a-number") == 8000
    assert catalog.clamp_context(None) == 8000


def test_normalise_need_falls_back_to_documents():
    assert catalog.normalise_need("chat") == "chat"
    assert catalog.normalise_need("fine_tune") == "fine_tune"
    assert catalog.normalise_need("bogus") == "documents"
    assert catalog.normalise_need(None) == "documents"


def test_context_spec_and_needs_are_copies():
    spec = catalog.context_spec()
    spec["headroom_gb"] = 99
    assert catalog.context_spec()["headroom_gb"] != 99
    needs = catalog.needs()
    needs[0]["title"] = "changed"
    assert catalog.needs()[0]["title"] != "changed"


# --------------------------------------------------------------------------- #
# Fit maths on the 12 GB dev box
# --------------------------------------------------------------------------- #

def test_fit_on_12gb_matches_sample_rows():
    box = machine()
    expected = {
        "kestrel-3.5-4b": ("fits", "Fits on GPU", 78.0),
        "kestrel-3.5-9b": ("fits", "Fits on GPU", 44.0),
        "lark-4-12b": ("fits", "Fits on GPU", 38.0),
        "fabrikam-oss-20b": ("partial", "Partial", 14.0),
        "kestrel-4-35b-a3b": ("streams", "Partial — streams", 32.6),
        "deepcurrent-r1-distill-32b": ("wont_fit", "Won't fit", None),
    }
    for model_id, (verdict, label, tps) in expected.items():
        fit = catalog.fit_model(model(model_id), box, 8000)
        assert fit["verdict"] == verdict, model_id
        assert fit["label"] == label, model_id
        assert fit["est_decode_tps"] == tps, model_id
        assert fit["estimated"] is True and fit["sample"] is True
        assert fit["pill"] in ("ok", "warn", "bad")


def test_fit_accepts_sample_false_for_local_models():
    fit = catalog.fit_model(model("kestrel-3.5-4b"), machine(), 8000, sample=False)
    assert fit["sample"] is False
    assert fit["verdict"] == "fits"


def test_deepcurrent_need_matches_the_mockup_number():
    fit = catalog.fit_model(model("deepcurrent-r1-distill-32b"), machine(), 8000)
    assert fit["gpu_need_gb"] == 22.1
    assert "needs 22.1 GB GPU memory" in fit["detail"]


def test_context_boundary_changes_the_verdict_for_kestrel_9b():
    box = machine()
    assert catalog.fit_model(model("kestrel-3.5-9b"), box, 18000)["verdict"] == "fits"
    assert catalog.fit_model(model("kestrel-3.5-9b"), box, 19000)["verdict"] == "wont_fit"


def test_no_gpu_means_nothing_fits():
    box = machine(vram_mb=0, ram_gb=32.0)
    for m in sample_data.MODELS:
        fit = catalog.fit_model(m, box, 8000)
        assert fit["verdict"] == "wont_fit"
        assert "no compatible GPU" in fit["detail"]


def test_8gb_gpu_fits_only_small_models():
    box = machine(vram_mb=8192)
    assert catalog.fit_model(model("kestrel-3.5-4b"), box, 8000)["verdict"] == "fits"
    assert catalog.fit_model(model("kestrel-3.5-9b"), box, 8000)["verdict"] == "wont_fit"
    assert catalog.fit_model(model("lark-4-12b"), box, 8000)["verdict"] == "wont_fit"
    assert catalog.fit_model(model("fabrikam-oss-20b"), box, 8000)["verdict"] == "partial"
    assert catalog.fit_model(model("kestrel-4-35b-a3b"), box, 8000)["verdict"] == "streams"


def test_24gb_gpu_fits_deepcurrent_and_scales_estimate():
    box = machine(vram_mb=24576)
    fit = catalog.fit_model(model("deepcurrent-r1-distill-32b"), box, 8000)
    assert fit["verdict"] == "fits"
    assert fit["est_decode_tps"] == 36.0
    kestrel9 = catalog.fit_model(model("kestrel-3.5-9b"), box, 8000)
    assert kestrel9["verdict"] == "fits"
    assert kestrel9["est_decode_tps"] == 88.0  # scale capped at 2x
    assert catalog.fit_model(model("kestrel-4-35b-a3b"), box, 8000)["verdict"] == "streams"


def test_streamed_model_needs_disk_space():
    box = machine(free_gb=20.0)
    fit = catalog.fit_model(model("kestrel-4-35b-a3b"), box, 8000)
    assert fit["verdict"] == "wont_fit"
    assert "free disk" in fit["detail"]


def test_streamed_model_needs_ram():
    box = machine(ram_gb=8.0)
    fit = catalog.fit_model(model("kestrel-4-35b-a3b"), box, 8000)
    assert fit["verdict"] == "wont_fit"
    assert "16 GB system RAM" in fit["detail"]


def test_partial_offload_needs_ram():
    box = machine(ram_gb=6.0)
    fit = catalog.fit_model(model("fabrikam-oss-20b"), box, 8000)
    assert fit["verdict"] == "wont_fit"
    assert "system RAM" in fit["detail"]


# --------------------------------------------------------------------------- #
# Catalogue
# --------------------------------------------------------------------------- #

def test_catalogue_counts_on_12gb_at_8k():
    data = catalog.catalogue("documents", machine(), 8000)
    assert data["sample"] is True
    assert "SAMPLE DATA" in data["notice"]
    assert data["data_source"] == "fixture"
    assert data["mode"] == "fixture"
    assert "Synthetic fixture" in data["data_source_label"]
    assert data["counts"] == {
        "total": 6, "fits": 3, "partial": 2, "wont_fit": 1, "runnable": 5,
    }
    assert data["machine"]["vram_gb"] == 12.0
    assert data["machine"]["has_gpu"] is True
    assert all(row["sample"] is True and row["fit"]["sample"] is True for row in data["models"])


def test_catalogue_for_fine_tune_is_empty():
    data = catalog.catalogue("fine_tune", machine(), 8000)
    assert data["models"] == []
    assert data["counts"]["total"] == 0


def test_catalogue_does_not_expose_internal_model_knobs():
    data = catalog.catalogue("documents", machine(), 8000)
    row = data["models"][0]
    for hidden in ("fit_mode", "kv_gb_per_1k", "ref_decode_tps", "ref_vram_gb", "architecture"):
        assert hidden not in row


# --------------------------------------------------------------------------- #
# Check record
# --------------------------------------------------------------------------- #

def test_check_record_is_sample_and_machine_aware():
    record = catalog.check_record("kestrel-4-35b-a3b", machine(), 8000)
    assert record["sample"] is True
    assert record["data_source"] == "fixture"
    assert record["id"] == "CR-SAMPLE-0005"
    assert record["sha256"].startswith("sample-")
    assert record["run_mode"] == "Streamed — model is larger than 12 GB VRAM"
    assert record["fit"]["verdict"] == "streams"
    assert record["refused"]
    assert record["install_allowed"] is True


def test_check_record_run_modes():
    assert catalog.check_record("kestrel-3.5-9b", machine(), 8000)["run_mode"] == "Fully on the GPU"
    assert catalog.check_record("fabrikam-oss-20b", machine(), 8000)["run_mode"] == "Partial — some layers on system RAM"
    assert catalog.check_record("deepcurrent-r1-distill-32b", machine(), 8000)["run_mode"] == "Not installable on this machine"
    assert catalog.check_record("kestrel-4-35b-a3b")["run_mode"] == "Set at fit time for this machine"


def test_check_record_wont_fit_is_not_installable():
    record = catalog.check_record("deepcurrent-r1-distill-32b", machine(), 8000)
    assert record["install_allowed"] is False
    assert "Refused" in record["refusal_reason"]


def test_check_record_unknown_model_returns_none():
    assert catalog.check_record("does-not-exist", machine(), 8000) is None
    assert catalog.check_record(None, machine(), 8000) is None


def test_check_record_is_a_copy():
    first = catalog.check_record("kestrel-4-35b-a3b", machine(), 8000)
    first["checks"][0]["label"] = "tampered"
    second = catalog.check_record("kestrel-4-35b-a3b", machine(), 8000)
    assert second["checks"][0]["label"] == "Source and uploader"


# --------------------------------------------------------------------------- #
# Install plan
# --------------------------------------------------------------------------- #

def test_install_plan_documents_has_index_step_and_sample_questions():
    plan = catalog.install_plan("kestrel-4-35b-a3b", "documents", machine(), 8000)
    assert plan["sample"] is True
    assert plan["data_source"] == "fixture"
    assert "nothing is downloaded" in plan["install_note"]
    keys = [step["key"] for step in plan["steps"]]
    assert "index" in keys and "hash" in keys
    assert all(step["sample"] is True for step in plan["steps"])
    assert len(plan["test_questions"]) == 3
    assert all(q["sample"] is True for q in plan["test_questions"])
    assert plan["fit"]["verdict"] == "streams"


def test_install_plan_chat_skips_the_folder():
    plan = catalog.install_plan("kestrel-3.5-9b", "chat", machine(), 8000)
    keys = [step["key"] for step in plan["steps"]]
    assert "index" not in keys and "nofolder" in keys
    assert all("sales_2024_2026.csv" not in q["citation"] for q in plan["test_questions"])


def test_install_plan_unknown_model_returns_none():
    assert catalog.install_plan("nope", "documents", machine(), 8000) is None


# --------------------------------------------------------------------------- #
# Deployment record
# --------------------------------------------------------------------------- #

def test_deployment_record_is_sample_and_carries_machine_facts():
    box = machine()
    before = copy.deepcopy(box)
    data = catalog.deployment_record("kestrel-4-35b-a3b", "documents", box, 8000)
    assert data["sample"] is True
    assert data["data_source"] == "fixture"
    assert data["blocked"] is False
    assert "SAMPLE DATA" in data["notice"]
    assert data["record_id"] == "DR-SAMPLE-0000"
    assert data["model"]["sha256"].startswith("sample-")
    assert data["measured"]["sample"] is True
    assert "SAMPLE measurement" in data["measured"]["label"]
    assert data["measured"]["decode_tps"] == 32.6
    assert data["acceptance"]["status"] == "passed"
    assert data["acceptance"]["sample"] is True
    assert len(data["acceptance"]["questions"]) == 3
    assert data["package"]["sample"] is True
    assert data["package"]["edition"] == "Enterprise"
    assert data["package"]["expires"] is None
    assert "plan" not in data and "renewal_items" not in data and "stop_note" not in data
    assert data["machine"]["gpu_name"] == "RenderGPU RX 4070 SUPER"
    assert data["assessment"]["label"] == "READY"
    assert box == before  # input not mutated


def test_deployment_record_chat_need_changes_data_line():
    data = catalog.deployment_record("kestrel-3.5-9b", "chat", machine(), 8000)
    assert "No folder read" in data["data"]["label"]
    assert data["measured"]["decode_tps"] == 44.0


def test_deployment_record_unknown_model_returns_none():
    assert catalog.deployment_record("nope", "documents", machine(), 8000) is None


# --------------------------------------------------------------------------- #
# Home — local status + watch fixture
# --------------------------------------------------------------------------- #

def test_home_defaults_to_sample_installed_model():
    data = catalog.home(None, machine(), 8000, "documents")
    assert data["sample"] is True
    assert data["data_source"] == "fixture"
    assert "SAMPLE DATA" in data["notice"]
    assert data["installed"]["model_id"] == "kestrel-4-35b-a3b"
    assert "SAMPLE" in data["installed"]["state"]
    assert all(item["sample"] is True for item in data["items"])
    assert data["stats"][2]["label"] == "Network checks"
    assert "Off" in data["stats"][2]["value"]
    assert data["stats"][3]["label"] == "Package"
    assert "1.x updates included" in data["stats"][3]["value"]
    assert "Nothing expires" in data["stats"][3]["sub"]
    assert data["machine"]["gpu_name"] == "RenderGPU RX 4070 SUPER"
    assert data["verified_models"] == len(sample_data.MODELS)
    assert "nothing expires" in data["footer"]
    assert "network checks off" in data["footer"]
    assert "Licence" not in [stat["label"] for stat in data["stats"]]
    assert "feed_configured" not in data and "next_feed" not in data


def test_home_reflects_selected_model():
    data = catalog.home("kestrel-3.5-9b", machine(), 8000, "chat")
    assert data["installed"]["model_name"] == "Kestrel 3.5 9B"
    assert data["stats"][0]["value"] == "Kestrel 3.5 9B · Q8_0"


def test_home_unknown_model_returns_none():
    assert catalog.home("nope", machine(), 8000, "documents") is None
