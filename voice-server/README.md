# Kumar Voice Server

Standalone, always-on neural TTS service for Kumar Bot and Jarviss. It runs Piper locally on the Oracle VM; Hugging Face is used only to download the model during the image build. Runtime synthesis does not call Hugging Face or a paid TTS API.

## Stack

- Oracle Cloud Ampere A1 (ARM64), target: 2 OCPUs / 12 GB RAM within Always Free limits.
- Piper TTS 1.9.0, Russian male voice `ru_RU-dmitri-medium`.
- FastAPI + Uvicorn, one worker and one synthesis slot to keep CPU/memory predictable.
- FFmpeg encodes Piper WAV output to MP3 for the existing Telegram and Android clients.
- Docker restart policy and health checks.
- Caddy provides HTTPS. The voice API itself is not published directly to the internet.

Dmitri is the initial voice because its model card identifies the Russian dataset as CC0. The model is medium quality at 22.05 kHz. Voice runtime and voice model have separate licenses; review both before commercial distribution.

## 1. Oracle VM

Create an Ubuntu 24.04 ARM64 VM in your Oracle home region. Select Ampere A1 with 2 OCPUs and 12 GB RAM if available. These are the published Always Free A1 monthly limits; capacity is not guaranteed in every region.

Install Docker Engine and the Compose plugin:

```bash
sudo apt update
sudo apt install -y docker.io docker-compose-v2
sudo systemctl enable --now docker
sudo usermod -aG docker "$USER"
```

Sign out and back in so the Docker group takes effect.

## 2. DNS and firewall

Create an A record such as `voice.example.com` pointing to the VM public IPv4 address.

Allow inbound TCP 80 and 443 in the Oracle VCN security list or network security group. If UFW is enabled:

```bash
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
```

Do not open port 8000. Docker exposes the app only to the internal Compose network; Caddy terminates HTTPS on 443.

## 3. Start the service

```bash
# kumar-bot is private: authenticate with GitHub CLI or your existing Git credentials first.
gh auth login
gh repo clone mihailthug-glitch/kumar-bot
cd kumar-bot/voice-server
cp .env.example .env
openssl rand -hex 32
nano .env
docker compose up -d --build
docker compose ps
docker compose logs -f voice-api
```

Set `VOICE_DOMAIN` to the DNS name and `VOICE_API_KEY` to the generated secret. First build compiles Piper for the VM architecture and downloads the ~63 MB voice model; it can take several minutes. Caddy obtains and renews the HTTPS certificate automatically after DNS and ports are correct.

Health check:

```bash
curl https://voice.example.com/health
```

Test synthesis:

```bash
curl -X POST https://voice.example.com/v1/tts \
  -H "Authorization: Bearer YOUR_VOICE_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"text":"Привет. Я Кумар. Проверка голоса."}' \
  --output kumar-test.mp3
```

## 4. Connect Kumar Bot

In the existing EthioDeploy service, add these environment variables:

- `KUMAR_VOICE_URL=https://voice.example.com`
- `KUMAR_VOICE_API_KEY=<same secret as VOICE_API_KEY>`

Redeploy Kumar Bot. When the voice server is healthy, Telegram voice replies and Jarviss TTS use Piper. If the remote service is not configured or temporarily fails, the current Edge TTS path remains as fallback.

## 5. Jarviss compatibility

No Android API change is required for the first rollout. Jarviss already authenticates and requests audio from the Kumar backend endpoint `/jarvis_tts_stream`; the backend will proxy MP3 from Kumar Voice Server while keeping the existing endpoint and auth contract. The Android app's system TTS fallback also remains intact.

## Operations

```bash
docker compose ps
docker compose logs --tail=200 voice-api
docker compose restart voice-api
docker compose pull caddy && docker compose up -d
```

The service is designed to restart after VM or container restarts. Always Free means no compute charge within the published limits, not a contractual uptime SLA. Oracle may reclaim an Always Free VM if, over a 7-day period, CPU P95 is below 20%, network use is below 20%, and (for A1) memory use is below 20%. A lightly used voice server can meet those conditions, so Oracle Always Free is not a guaranteed 24/7 host. Check the current idle-instance policy, region capacity, VM status and disk usage. If the service must never disappear, use a small paid VPS instead. Back up the Compose directory and the `.env` secret securely.

## Security

- Keep `.env` private; never commit the API key.
- Keep port 8000 private.
- Use HTTPS through Caddy.
- The API accepts only bearer-authenticated requests and limits text length and concurrent synthesis.
- No audio or text is written to disk by the service.
