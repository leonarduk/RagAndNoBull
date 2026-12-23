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
