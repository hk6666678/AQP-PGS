import io

import pytest
from openpyxl import load_workbook
from test_boundary_conditions import _demo_login
from test_boundary_conditions import demo_db as demo_db_fixture  # noqa: F401


@pytest.mark.parametrize("algorithm", ["softmax_logistic", "decision_tree", "mlp"])
def test_saved_model_predicts_after_app_restart(demo_db, algorithm):
    database, _, _ = demo_db
    client, headers = _demo_login(database)
    trained = client.post("/api/triclass/train", headers=headers, json={"algorithm": algorithm}).json()
    assert trained["persisted"]
    restarted, _ = _demo_login(database)
    model = restarted.get("/api/triclass/models/latest").json()["model"]
    assert model["id"] == trained["model_id"]
    original = trained["predictions"][0]
    result = restarted.get("/api/triclass/predict", params={"student_id": original["student_id"]}).json()
    prediction, = result["predictions"]
    assert prediction["probs"] == original["probs"]
    assert prediction["feature_attributions"] or prediction["decision_path"]



def test_history_activation_preview_and_parameter_staleness(demo_db):
    database, _, _ = demo_db
    client, headers = _demo_login(database)
    first = client.post("/api/triclass/train", headers=headers, json={"algorithm": "decision_tree"}).json()
    preview = client.post("/api/triclass/train", headers=headers, json={"persist": False}).json()
    assert not preview["persisted"]
    assert client.get("/api/triclass/models").json()["active_model_id"] == first["model_id"]
    second = client.post("/api/triclass/train", headers=headers, json={"algorithm": "mlp"}).json()
    history = client.get("/api/triclass/models").json()
    assert [item["version"] for item in history["items"]] == [2, 1]
    assert history["active_model_id"] == second["model_id"]
    url = f"/api/triclass/models/{first['model_id']}/activate"
    assert client.post(url).status_code == 403
    assert client.post(url, headers=headers).json()["active_model_id"] == first["model_id"]
    model = client.get("/api/triclass/models/latest").json()["model"]
    assert model["id"] == first["model_id"]
    assert model["params_stale"] is False
    assert "predictions" not in model and "model_artifact_json" not in model

    predictions = client.get("/api/triclass/predict", params={"model_id": second["model_id"]}).json()["predictions"]
    export = client.get("/api/triclass/export.xlsx", params={"model_id": second["model_id"]})
    assert export.status_code == 200, export.text
    rows = list(load_workbook(io.BytesIO(export.content), read_only=True).active.values)
    assert {row[1]: row[6] for row in rows[1:]} == {row["student_number"]: row["model_label"] for row in predictions}
    original = client.get("/api/evaluation/params").json()
    update = client.put("/api/evaluation/params", headers=headers, json={
        "weights": original["weights"], "top_threshold": 91, "warning_threshold": original["warning_threshold"],
    })
    assert update.status_code == 200, update.text
    assert client.get("/api/triclass/models/latest").json()["model"]["params_stale"] is True
