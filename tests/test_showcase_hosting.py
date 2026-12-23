import re
from pathlib import Path

import yaml

from app.providers import parse_config
from showcase.settings import load_serving, prices_for


def test_the_sample_settings_for_a_hosted_page_load_and_price_every_model():
    guide = Path("docs/hosting-options.md").read_text(encoding="utf-8")
    config = parse_config(yaml.safe_load(re.search(r"```yaml\n(.*?)```", guide, re.DOTALL)[1]))
    serving = load_serving(config)
    assert serving.hosts and serving.visitor_header and serving.spending.monthly_cap > 0
    assert set(prices_for(list(config.roles.values()), serving.spending)) == {role.model for role in config.roles.values()}


def test_a_file_that_may_hold_keys_never_reaches_the_image():
    rules = [line for line in Path(".dockerignore").read_text(encoding="utf-8").splitlines() if line and not line.startswith("#")]
    assert rules[0] == "*" and rules[-2:] == ["config.yaml", "**/.env*"]  # the last rule that fits a file decides
    assert not {"!config.yaml", "!*.yaml", "!data", "!."} & set(rules)
