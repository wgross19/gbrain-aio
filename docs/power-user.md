# Advanced GBrain settings

Check [installation](../README.md) for the public form and [upgrading](upgrading.md) before changing any mount. The [configuration reference](customization-guide.md) describes source settings. Confirm each one exists in your image.

## Embeddings and chat

Set `OLLAMA_BASE_URL` to a reachable OpenAI-compatible endpoint, for example `http://<ollama-host>:11434/v1`. The default embedding model is `ollama:embeddinggemma` with 768 dimensions. Confirm that the server has the model. An empty endpoint is not proof of a working embedding pipeline. Test search and a new embedding. Preserve the existing model and width when updating a populated installation.

Set `CHAT_MODEL` to an available model appropriate for the data. A model served through a local endpoint can still use a cloud service. Check the provider before sending private material. Apply persistent changes through the template and verify them after recreation.

## OAuth, TLS and MCP

The admin dashboard and MCP share one HTTPS origin, normally `https://<server>:3132`. For a custom host port or name, make the public URL, certificate names and OAuth origin agree. Verify the certificate independently before trusting it. With the consolidated mapping, the public certificate is under `caddy/certs/ca.pem` in Appdata Root. For split storage, look under `certs/` on the Caddy mount. Never distribute the private key.

Register scoped OAuth clients for the intended source. Agents use MCP and never receive `DATABASE_URL`. An existing page can be readable while writing is blocked. Verify both operations with a test page.

## Storage and maintenance

Use the Brain Path for documents, separate from appdata. New templates map it to `/source/brain` with source ID `brain`. Check `BRAIN_UID` and `BRAIN_GID` against actual ownership before changing them. The defaults are `99` and `100`. Back up the document repository, including hidden files, and its matching database, home and TLS state.

The s6 services schedule autopilot every 30 minutes, dream at 02:00 and doctor on Monday at 06:00 by default. Check the configured time zone. Keep self-upgrade in notify mode so the installed build remains identifiable. Leave optional remediation and Git push settings disabled on recovery copies. Do not let two instances write to one share or push to the same remote.
