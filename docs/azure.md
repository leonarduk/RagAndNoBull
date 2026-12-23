# Using Azure OpenAI

Status: built and tested offline, 23 December 2026. **It has never been run against Azure.** No account, key or spending limit exists yet.

Azure OpenAI can serve the embed, generate and judge roles. It uses the same client as DeepSeek, with no new package.

## What is different about Azure

Checked in Microsoft's documentation on 23 December 2026.

| Topic | What Azure needs | How it is handled |
|---|---|---|
| Address | `https://YOUR-RESOURCE.openai.azure.com/openai/v1` ([v1 API](https://learn.microsoft.com/en-us/azure/foundry/openai/api-version-lifecycle)) | Any other form is refused when the configuration loads |
| API version | None. The v1 API no longer needs `api-version` | Not sent |
| Key | In an `api-key` header ([reference](https://learn.microsoft.com/en-us/rest/api/microsoft-foundry/azureopenai/chat)) | Read from an environment variable. A key in the configuration file is refused |
| Model name | The name of **your deployment**, not of the model | Goes in `model` |
| Temperature | [Most reasoning models reject it](https://learn.microsoft.com/en-us/azure/foundry/openai/how-to/reasoning) | Set `send_temperature: false` on the role |
| Content filter | Can cut a reply off | Reported as an error, not shown as an answer |

## What it may be used for

- **Azure always counts as hosted.** Text from a source marked `local_only: true` is never sent. `ask` stops with a message if its search finds such text.
- **The trip agent refuses it,** because a trip is personal.
- **Start with `generate` or `judge`, and keep `embed` local.** Both Renfe pages in `travel` are `local_only`, so Azure can't embed them. The index would be incomplete, and the evals refuse an incomplete index.

## Setting it up

Only the owner can do steps 1 to 4, because they involve an account, payment and a key.

1. **Create an Azure account and a Foundry resource.** [Microsoft's deployment guide](https://learn.microsoft.com/en-us/azure/foundry/foundry-models/how-to/deploy-foundry-models) asks for a subscription with a valid payment method.
2. **Limit the cost before the first call.**
   - An ordinary [Azure budget](https://learn.microsoft.com/en-us/azure/cost-management-billing/costs/tutorial-acm-create-budgets) sends alerts but **does not stop spending**, and costs appear 8 to 24 hours late.
   - Foundry has [cost controls](https://learn.microsoft.com/en-us/azure/foundry/concepts/manage-costs) that can block requests. They are in preview.
   - Azure's own [spending limit](https://learn.microsoft.com/en-us/azure/cost-management-billing/manage/spending-limit) covers free and credit subscriptions only, not pay-as-you-go.
   - A low tokens-per-minute quota on the deployment also slows any mistake.
3. **Deploy a chat model** that supports the Chat Completions API. Name the deployment after the model, because eval results record the deployment name. Check the [retirement schedule](https://learn.microsoft.com/en-us/azure/foundry/openai/concepts/model-retirement-schedule) first: `gpt-4.1-mini`, for example, is already marked deprecated.
4. **Put the key in an environment variable** called `AZURE_OPENAI_API_KEY`. Never put it in a file in this folder or paste it into a chat.
5. **Edit `config.yaml`:**

   ```yaml
   providers:
     azure:
       api: azure
       base_url: https://YOUR-RESOURCE.openai.azure.com/openai/v1
       api_key_env: AZURE_OPENAI_API_KEY
   roles:
     generate:
       provider: azure
       model: YOUR-DEPLOYMENT
       send_temperature: false   # for a reasoning model; remove it for a model that accepts a temperature
   ```

6. **Ask one question** and check the answer and its sources:

   ```
   python -m app ask travel "At what amount must cash be declared when entering Spain?"
   ```

| If you see | It probably means |
|---|---|
| HTTP 401 | The key is wrong, or belongs to another resource |
| HTTP 404 | `model` is not the name of a deployment |
| HTTP 400 that names `temperature` | Add `send_temperature: false` |
| HTTP 429 | The deployment's quota is used up. There is no automatic retry, so an eval run would stop |

## What has not been checked

- A real call of any kind. The tests use a stand-in that follows the rules above, so they can't show that the rules are complete.
- How good the answers are, or what they cost.
- The relevance cut-off (`min_score`) with an Azure embedding model. It was set for the local model and would need measuring again.
- Results without a temperature setting may vary more between runs. Allow for that when comparing evals.

Microsoft says prompts and replies are [not used to train foundation models](https://learn.microsoft.com/en-us/azure/foundry/responsible-ai/openai/data-privacy). It may store some for abuse checks, and a "Global" deployment may process them in any region.
