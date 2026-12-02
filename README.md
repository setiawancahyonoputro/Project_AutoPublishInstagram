# Pembuat Postingan Instagram Properti Mingguan

Sistem otomatis untuk mengumpulkan berita properti terbaru (7 hari terakhir), menyaring & meranking topik paling relevan (KPR, suku bunga, FLPP, regulasi PPN DTP, investasi, dan pasar hunian), lalu menghasilkan **Instagram Carousel 1080×1350 PNG**, **IG Story 1080×1920 PNG**, dan **Caption + Hashtag** siap posting — lengkap dengan **Web Studio Preview/Editor**, **Penjadwal Mingguan**, **Instagram Graph API Publisher**, serta template siap impor untuk **n8n** dan **Flowise**.

---

## Fitur Utama

1. **Pengumpul Berita Properti Otomatis (`src/news_fetcher.py`)**
   - Mengambil feed RSS properti Indonesia (dan preset Global/English) dalam jendela 7 hari terakhir.
   - Menyaring noise non-properti, membuang berita duplikat lintas media, menjaga variasi kategori, dan mencatat riwayat (`data/history.json`) agar berita tidak berulang di minggu berikutnya.
2. **Penulis Konten Editorial Ganda (`src/post_writer.py`)**
   - **Mode Offline Otomatis (Tanpa API Key)**: langsung menghasilkan 7 slide terstruktur + caption profesional berbahasa Indonesia atau Inggris.
   - **Mode AI LLM (Opsional)**: otomatis aktif jika Anda mengisi `OPENAI_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`, atau `OLLAMA_BASE_URL` di `.env`.
3. **Renderer Visual HD 1080×1350 & Story 1080×1920 (`src/visual_renderer.py`)**
   - Merender template HTML/CSS editorial melalui headless Chrome/Edge (dengan fallback Pillow) menjadi PNG tajam.
   - 3 pilihan tema: `editorial_luxury`, `modern_dark`, `clean_minimal`.
4. **Web Studio Lokal (`src/web_app.py`)**
   - Preview carousel interaktif, edit teks slide & caption, render ulang PNG instan, lihat daftar berita sumber, unduh ZIP, dan kelola branding.
5. **Auto-Publish Instagram Graph API & Webhook (`src/instagram_publisher.py`)**
   - Mendukung publikasi carousel resmi via Meta Graph API (dengan dukungan Cloudinary / `PUBLIC_IMAGE_BASE_URL`) serta mode *dry-run*.
6. **Integrasi n8n & Flowise (`integrations/`)**
   - `integrations/n8n/weekly_property_ig_workflow.json` — workflow n8n lengkap (Schedule Trigger -> 3 RSS Properti -> Merge -> Filter 7 Hari, Scoring, & Anti-Duplikat -> Routing Flowise/OpenAI -> Normalisasi 7 Slide -> Render PNG -> Cabang Auto-Publish IG Graph API / Notifikasi Review).
   - `integrations/flowise/property_ig_writer_chatflow.json` — Chatflow penulis editorial dengan `PromptTemplate` + `StructuredOutputParser` (skema JSON lengkap).
   - `integrations/flowise/property_ig_autonomous_agentflow.json` — Tool Agent Flowise mandiri dengan 2 Custom Tool JS (`fetch_property_news_rss` dan `render_instagram_carousel`).
   - Seluruh JSON & diagram alur node dapat dilihat dan disalin langsung melalui tab **Logika n8n & Flowise JSON** di Web Studio.

---

## Cara Pakai Cepat

### 1. Generate Edisi Mingguan Sekarang (CLI)
```powershell
python cli.py generate
```
Opsi tambahan:
```powershell
python cli.py generate --theme modern_dark --stories 4 --ignore-history
```
Hasil tersimpan di `output/<YYYY-Www>/` (`slides/slide_01.png` ... `slide_07.png`, `slides/story.png`, `caption.txt`, `preview.html`).

### 2. Buka Web Studio (Preview, Edit & Export ZIP)
```powershell
python cli.py studio --open
```
Atau jalankan server saja di `http://127.0.0.1:8787`:
```powershell
python cli.py studio
```

### 3. Aktifkan Jadwal Mingguan Otomatis
- **Opsi A — Windows Task Scheduler (Direkomendasikan di Windows)**:
  ```powershell
  powershell -ExecutionPolicy Bypass -File .\scripts\setup_weekly_schedule.ps1 -DayOfWeek Monday -Time "08:00"
  ```
- **Opsi B — Daemon Python**:
  ```powershell
  python cli.py daemon --day monday --time 08:00
  ```
- **Opsi C — n8n / Flowise**:
  Impor file JSON di folder `integrations/n8n/` atau `integrations/flowise/` ke instance n8n/Flowise Anda.

---

## Publikasikan Secara Online (Vercel / Render / Docker)

Proyek ini sudah disiapkan agar dapat diakses publik melalui URL:

1. **Vercel (`api/index.py` + `vercel.json`)**
   - Pastikan folder tidak membawa `.env` rahasia (sudah diabaikan via `.vercelignore`).
   - Jalankan di root proyek:
     ```powershell
     npx vercel --prod
     ```
   - Di Vercel serverless (filesystem read-only tanpa Chrome), aplikasi otomatis menampilkan edisi bawaan (`output/2026-W49`), menyimpan edisi baru sementara di `/tmp/ig_studio/`, dan merender PNG menggunakan engine Pillow bertema.
2. **Render / Railway / Docker (`Dockerfile` + `render.yaml`)**
   - Sudah menyertakan `chromium` dan `fonts-dejavu-core` sehingga hasil render HTML-to-PNG identik dengan versi desktop.
   - Push repo ini ke GitHub lalu hubungkan ke Render (Blueprint `render.yaml`) atau build container Docker:
     ```powershell
     docker build -t ig-properti-mingguan .
     docker run -p 8787:8787 ig-properti-mingguan
     ```

---

## Konfigurasi Opsional (`.env`)

Salin `.env.example` menjadi `.env` jika ingin mengaktifkan:
- **AI Writer**: isi salah satu `OPENAI_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`, atau `OLLAMA_BASE_URL`.
- **Auto-Publish Instagram**: isi `IG_USER_ID`, `IG_ACCESS_TOKEN`, dan `CLOUDINARY_CLOUD_NAME` + `CLOUDINARY_UPLOAD_PRESET` (atau `PUBLIC_IMAGE_BASE_URL`).
- **Notifikasi Webhook**: isi `NOTIFY_WEBHOOK_URL` (Telegram/Discord/Slack/n8n).
