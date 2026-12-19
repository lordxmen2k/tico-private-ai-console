# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
from tico_console import product, sample_data


def test_sample_flag_and_notice_are_explicit():
    assert sample_data.SAMPLE is True
    assert "SAMPLE DATA" in sample_data.SAMPLE_NOTICE
    assert "not a real" in sample_data.SAMPLE_NOTICE.lower() or "no real" in sample_data.SAMPLE_NOTICE.lower()
    assert "synthetic fixture" in sample_data.SAMPLE_NOTICE.lower()
    assert not hasattr(sample_data, "PLAN")
    assert not hasattr(sample_data, "FEED")


def test_product_needs_are_static_options_not_fixture():
    ids = [n["id"] for n in product.NEEDS]
    assert ids == ["chat", "documents", "fine_tune"]
    for need in product.NEEDS:
        assert need["title"] and need["summary"]
        assert need["meta"]
        assert "sample" not in need
    fine = next(n for n in product.NEEDS if n["id"] == "fine_tune")
    assert fine["continue_enabled"] is False
    assert "FineTuneKit Studio" in fine["summary"]
    assert product.CONTEXT["min"] < product.CONTEXT["default"] < product.CONTEXT["max"]


def test_every_model_is_labelled_sample_and_has_a_check_record():
    ids = set()
    for model in sample_data.MODELS:
        assert model["sample"] is True
        assert model["id"] not in ids
        ids.add(model["id"])
        assert model["check_record_id"].startswith("CR-SAMPLE-")
        assert model["verified"].endswith("(sample)")
        assert "sample" in model["licence_note"].lower()
        record = sample_data.CHECK_RECORDS[model["id"]]
        assert record["sample"] is True
        assert record["id"] == model["check_record_id"]


def test_model_names_are_synthetic_stand_ins():
    names = " ".join(m["name"] for m in sample_data.MODELS)
    assert len(sample_data.MODELS) == 6
    assert "Kestrel" in names and "Lark" in names
    assert "DeepCurrent" in names and "Fabrikam" in names
    licences = " ".join(m["licence"] for m in sample_data.MODELS)
    assert "Lark Terms" in licences


def test_check_record_provenance_is_obviously_fake():
    for record in sample_data.CHECK_RECORDS.values():
        assert record["sha256"].startswith("sample-")
        assert record["commit"].startswith("sample-")
        assert "sample" in record["source"]
        assert "sample" in record["checked_at"].lower()
        assert record["status"] == "verified"
        assert len(record["checks"]) == 7
        assert all(check["passed"] for check in record["checks"])
        for refused in record["refused"]:
            assert "(sample)" in refused["title"]


def test_package_is_self_contained_and_labelled_sample():
    package = sample_data.PACKAGE
    assert package["sample"] is True
    assert package["edition"] == "Enterprise"
    assert "1.x" in package["updates"]
    assert package["expires"] is None
    assert "Nothing expires" in package["expires_label"]
    assert "server" in package["server_dependency"].lower()
    assert "offline machine-bound licence" in package["licence_enforcement"].lower()
    assert "no licence gate" not in package["licence_enforcement"].lower()


def test_test_questions_are_sample_for_both_needs():
    for need in ("documents", "chat"):
        questions = sample_data.TEST_QUESTIONS[need]
        assert len(questions) == 3
        assert all(q["sample"] is True for q in questions)
        assert all("(sample)" in q["answer"].lower() or "sample" in q["citation"] for q in questions)


def test_deployment_and_watch_notifications_are_labelled_sample():
    assert sample_data.DEPLOYMENT["sample"] is True
    assert "sample" in sample_data.DEPLOYMENT["record_id"].lower()
    assert "next_check" not in sample_data.DEPLOYMENT
    assert "support_days" not in sample_data.DEPLOYMENT
    notifications = sample_data.WATCH_NOTIFICATIONS
    assert len(notifications) >= 3
    assert all(item["sample"] is True for item in notifications)
    assert all("(sample)" in item["at_label"] for item in notifications)


def test_client_and_install_data_are_sample():
    assert sample_data.CLIENT["sample"] is True
    assert "sample" in sample_data.CLIENT["name"].lower()
    assert sample_data.INSTALL_DATA_SUMMARY["sample"] is True
