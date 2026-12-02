Run:
```sh
scripts/bootstrap.sh
```

It takes about 10–15 minutes and ends with `Done: open http://localhost:8065 …`.

Your run starts from a slightly easier point than a reviewer's: the downloaded images, your existing `.env` and the already-built plugin are still on disk. To match a reviewer exactly, run this first:
```sh
mv .env .env.mine && cp .env.example .env   # then add your OPENAI_API_KEY (and JEV_API_KEY for the judge)
rm -rf .local/plugin-build                  # forces the Go build of the plugin
```