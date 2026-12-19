# Advanced GBrain settings

Check [installation](../README.md) for the public form and [upgrading](upgrading.md) before changing any mount. The [configuration reference](customization-guide.md) describes source settings. Confirm each one exists in your image.

## Embeddings and chat

Set `OLLAMA_BASE_URL` to a reachable OpenAI-compatible endpoint, for example `http://<ollama-host>:11434/v1`. The default embedding model is `ollama:embeddinggemma` with 768 dimensions. Confirm that the server has the model. An empty endpoint is not proof of a working embedding pipeline. Test search and a new embedding. Preserve the existing model and width when updating a populated installation.

To enable chat on a new installation, explicitly select `CHAT_PROVIDER` and set `CHAT_MODEL` to an available model appropriate for the data. A model served through a local endpoint can still use a cloud service. Check the provider before sending private material. Change saved model selections using native GBrain configuration and verify them after recreation. The template supplies initial choices and runtime endpoints.

## OAuth, TLS and MCP

The admin dashboard and MCP share one HTTPS origin, normally `https://<server>:3132`. For a custom host port or name, make the public URL, certificate names and OAuth origin agree. Verify the certificate independently before trusting it. With the consolidated mapping, the public certificate is under `caddy/certs/ca.pem` in Appdata Root. For split storage, look under `certs/` on the Caddy mount. Never distribute the private key.

Register scoped OAuth clients for the intended source. Agents use MCP and never receive `DATABASE_URL`. An existing page can be readable while writing is blocked. Verify both operations with a test page.

## Storage and maintenance

Use the Brain Path for documents, separate from appdata. The upcoming template mounts it at `/source/brain`. A new empty library uses `default`. A newly adopted library uses `brain`. For a populated plain folder or tracked checkout, [preview and accept the first import](self-sufficient-spec.md#review-a-plain-folder-before-import) after backing it up. Existing IDs and visibility remain unchanged. Check `BRAIN_UID` and `BRAIN_GID` against actual ownership before changing them. The defaults are `99` and `100`. Back up the document repository, including hidden files, and its matching database, home and TLS state.

Automatic jobs are off by default on new and existing installations. Review [model use, purge rules and queued work](customization-guide.md#scheduled-work-and-data-retention) before setting `AIO_BACKGROUND_TASKS=true`. The worker, autopilot, dream and weekly doctor wait for startup checks. This option is separate from first import and AIO backup scheduling. Container upgrades own the installed GBrain revision. Automatic staging and Git pushes have been retired. Keep all optional work disabled on recovery copies. Never let two instances write to one share.
