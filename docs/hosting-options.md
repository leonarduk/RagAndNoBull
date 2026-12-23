# Where to host the public page

Prices read from the providers' own pages on 23 December 2026, before tax. AWS was left out on purpose. Nothing has been signed up for, bought or put online.

## Recommendation

**Railway for the page, and Qwen3.5-9B on DeepInfra for the answers.** Expect about $5 a month, plus about $0.25 for every 1,000 questions.

- **Railway** is the only host here with ordinary disk storage and a hard limit on its own bill. The lowest limit is $10 a month, and reaching it takes the page offline.
- **Qwen3.5-9B** is the model family our tests used, so the scores are most likely to carry over. It is also the cheapest answer model here. DeepInfra says it does not train on what is sent, and does not store it on disk.
- **Suggested limits:** set the hard ones first, at the companies themselves: $10 on Railway, and a small prepaid balance with a monthly limit on DeepInfra. Then $2 a month in our own cap, which is roughly 8,000 questions. Ours closes the page politely, but it is a file on the server's disk and is only as safe as that disk.

**The catch: search has to be tested again.** Our embedding model, `nomic-embed-text`, was not on DeepInfra's list. Either use one it does have, such as `bge-base-en-v1.5` ($0.005 per million tokens), build a new index and measure a new relevance cut-off, or run `nomic-embed-text` beside the page, which needs more memory. The first is simpler to host and costs almost nothing to test.

**Choose differently if:**

- **a named EU location matters most:** DeepInfra does not say where it processes data. Mistral does so in the EU by default, and its smallest model costs about the same, but we have not tested it.
- **a UK server matters most:** Fly.io has London, but only sends alerts about its bill and does not cap it.

## Hosts

For one always-on server with 1 GB of disk. The page used about 50 MB of memory in a local run, so 512 MB is plenty when the models are hosted. 2 GB is a guess at what running `nomic-embed-text` beside it needs.

| Host | 512 MB | 2 GB | Hard limit on the bill? | Nearest location |
| --- | --- | --- | --- | --- |
| [Railway](https://docs.railway.com/reference/pricing/plans) | $5 plan, which includes $5 of use. Memory is $10 a GB, so a full 512 MB is about $5.15 with disk, plus processor time | About $20.15, plus processor time | **[Yes](https://docs.railway.com/reference/usage-limits), from $10** | Amsterdam |
| [Fly.io](https://docs.fly.io/about/pricing) | $4.34 | $14.56 | [No, alerts only](https://docs.fly.io/about/billing) | London |
| [Render](https://render.com/pricing) | $7.25 | $25.25 | Not for servers | Frankfurt |
| [Hetzner](https://www.hetzner.com/cloud/regular-performance) | €5.49 to €6.49 (1 GB) | €9.99 to €11.99 | [No, alerts only](https://docs.hetzner.com/cloud/billing/faq) | Germany, Finland |
| [Azure Container Apps](https://learn.microsoft.com/en-us/azure/container-apps/billing) | About $6 idle, $20 busy | About $29 idle, $101 busy | [Not on pay-as-you-go](https://learn.microsoft.com/en-us/azure/cost-management-billing/manage/spending-limit) | London |
| [Google Cloud Run](https://cloud.google.com/run/pricing) | About $10 idle | About $19 idle | [Yes, but delayed](https://docs.cloud.google.com/billing/docs/how-to/budgets-spend-caps) | Belgium, London |
| [Hugging Face](https://huggingface.co/pricing) | $9 if it may sleep, $31 always on | The same | Prepaid credit | Not found |

- **Hetzner** showed every shared server as unavailable that day. We would also have to look after the server and HTTPS ourselves.
- **Cloud Run and Hugging Face** lose local files on a restart, and [Cloud Run's storage lacks file locking](https://docs.cloud.google.com/run/docs/configuring/services/cloud-storage-volume-mounts). The spending record is a file, so forgetting it would reset the cap.
- **Azure** stores files on a network share, where a SQLite file may not lock safely.
- **On every host,** the record of what was spent is a file on the disk at `/data`. If that disk is lost, our cap starts again from zero, so set the provider's limit too.
- Railway, Azure and Cloud Run figures are worked out from their hourly or per-GB rates.

## Models

1,000 questions means about 2,300 tokens read and 110 written each, from our own runs.

| Model | Read / written, per million tokens | 1,000 questions | Hard limit? | Trained on? | Where |
| --- | --- | --- | --- | --- | --- |
| [Qwen3.5-9B on DeepInfra](https://deepinfra.com/Qwen/Qwen3.5-9B) | $0.10 / $0.15 | $0.25 | Prepaid, or [a limit you set](https://deepinfra.com/pricing) | [No](https://docs.deepinfra.com/account/data-privacy) | Not stated |
| [Mistral 5 Nano](https://docs.mistral.ai/inference/pricing) | $0.105 / $0.30 | $0.27 | [Yes](https://docs.mistral.ai/admin/billing-usage/limits) | Can be turned off | [EU](https://help.mistral.ai/en/articles/347629-where-do-you-store-my-data-or-my-organization-s-data) |
| [GPT-6 Luna](https://developers.openai.com/api/docs/pricing) | $0.10 / $0.50 | $0.29 | [Yes](https://developers.openai.com/api/docs/guides/spend-limits) | [No](https://developers.openai.com/api/docs/guides/your-data) | EU only by arrangement |
| [Claude Haiku 5.5](https://platform.claude.com/docs/en/about-claude/pricing) | $0.10 / $0.50 | $0.29 or more | [Yes](https://platform.claude.com/docs/en/api/rate-limits) | [No](https://privacy.claude.com/en/articles/7996868-is-my-data-used-for-model-training) | US or worldwide |
| [DeepSeek Flash](https://api-docs.deepseek.com/quick_start/pricing) | $0.15 / $0.60, double at peak times | $0.41 to $0.83 | Prepaid | [Yes, unless you email to opt out](https://cdn.deepseek.com/policies/en-US/deepseek-privacy-policy.html) | China |
| [Gemini 3.1 Flash-Lite](https://aistudio.google.com/docs/pricing) | $0.25 / $1.50 | $0.74 | [Prepaid](https://aistudio.google.com/docs/billing) | [No, if paid](https://aistudio.google.com/docs/terms) | Worldwide |

- **DeepSeek** already judges our tests, but visitors' questions would be used for training by default and kept in China. That is a poor fit for a public page.
- **Claude** would need a new client: Anthropic says its OpenAI-style address is [not meant for long-term use](https://platform.claude.com/docs/en/api/openai-sdk), and it rejects our temperature setting.
- **Azure OpenAI** prices could not be read from its page.
- **Not tested:** none of these has answered our questions yet. Run the evals on the chosen model before showing it to anyone.

## What happens after you choose

**You:**

1. Open the two accounts and accept their terms.
2. Add prepaid credit, with automatic top-up off. Set the provider's own monthly limit too.
3. Set Railway's hard limit, and store the model's key in Railway as `DEEPINFRA_API_KEY`.

**Then, in the project:**

1. Save the settings below as `config.hosted.yaml`, with the page's real address. It names the key's variable and never holds the key.
2. On this computer, with the key set, run `python -m showcase build travel --root data/hosted --config config.hosted.yaml`, then `score` and `baseline` with the same two options. This is the first paid step: well under $0.10. Choose the new cut-off from these results, then commit the baseline.
3. Build the `Dockerfile` and check it here.
4. Put it online for you alone first. Test the visitor limit from two connections, and set `monthly_cap: 0` once to see it close.
5. Schedule `refresh` on the server and turn on `watch` ([how](showcase.md#keeping-it-healthy)). Until then the pages never update. Visitors can see that from the retrieval dates, and `watch` raises an alert after 8 days without a check.

```yaml
providers:
  deepinfra:
    base_url: https://api.deepinfra.com/v1/openai
    api_key_env: DEEPINFRA_API_KEY
roles:
  embed:
    provider: deepinfra
    model: BAAI/bge-base-en-v1.5
    query_prefix: "Represent this sentence for searching relevant passages: "
    # min_score:             # measure it for this model, then set it. Ours (0.65) is for another model
  generate:
    provider: deepinfra
    model: Qwen/Qwen3.5-9B
    reasoning_effort: none
showcase:
  hosts: [the-page.up.railway.app]   # change this to the real address: any other name is refused
  visitor_header: X-Real-IP          # Railway's documented header. Check it once the page is online
  limits: { at_once: 4, waiting: 8 }
  spending:
    monthly_cap: 2
    prices:
      Qwen/Qwen3.5-9B: { input: 0.10, output: 0.15 }
      BAAI/bge-base-en-v1.5: { input: 0.005 }
```

These settings load, but have not been used with a real account.
