"""运行参数版本（预设）的语义回归。

重点不是 CRUD，而是「本地版本不能碰外部通道」这条边界：
历史上改本地模型时顺手覆盖了外部地址，线上外部通道直接不可用。
"""

from __future__ import annotations

import pytest

from app.services.assistant_presets import PresetError, merge_values, snapshot_values

CURRENT = {
    "local_base_url": "http://host.docker.internal:47832/v1",
    "local_api_key": "local-secret",
    "local_model": "qwen4-35b-a3b-compact",
    "local_timeout_s": 180,
    "external_base_url": "https://discovery-api.example.org/v1",
    "external_api_key": "external-secret",
    "external_model": "deepseek-v4.1-flash-1017",
    "external_timeout_s": 120,
    "llm_usage_policy": "local_only",
}


def test_local_snapshot_keeps_external_and_keys_out():
    values = snapshot_values(CURRENT, "local")
    assert values["local_base_url"] == CURRENT["local_base_url"]
    assert values["llm_usage_policy"] == "local_only"
    assert not any(key.startswith("external_") for key in values)
    assert not any(key.endswith("_api_key") for key in values)


def test_apply_local_preset_never_touches_external_channel():
    values = snapshot_values(CURRENT, "local")
    # 本地版本做好之后，外部通道被别人改过；应用本地版本不能把它改回去
    changed = {
        **CURRENT,
        "external_base_url": "https://new-external.example.org/v1",
        "external_model": "deepseek-v4.2-flash",
        "external_api_key": "rotated-secret",
    }
    merged = merge_values(changed, values)
    assert merged["local_model"] == "qwen4-35b-a3b-compact"
    assert merged["external_base_url"] == "https://new-external.example.org/v1"
    assert merged["external_model"] == "deepseek-v4.2-flash"
    assert merged["external_api_key"] == "rotated-secret"


def test_preset_values_cannot_overwrite_api_keys():
    merged = merge_values(
        CURRENT,
        {"local_api_key": "", "external_api_key": "hijacked", "local_model": "x"},
    )
    assert merged["local_api_key"] == "local-secret"
    assert merged["external_api_key"] == "external-secret"
    assert merged["local_model"] == "x"


def test_unknown_scope_is_rejected():
    with pytest.raises(PresetError):
        snapshot_values(CURRENT, "everything")