# itu-mcp

**İstanbul Teknik Üniversitesi (İTÜ)** için sıfırdan geliştirilmiş, açık kaynaklı **MCP sunucusu**. Claude Code, Claude Desktop, Cursor, VS Code, Codex, Antigravity ve yerel (stdio) MCP sunucularını destekleyen diğer araçlarla çalışır.  
Tek bir kurulumla **İTÜ Ninova**, **İTÜ OBS / Kepler (salt-okunur)** ve **İTÜMail** servislerine güvenli şekilde bağlanır.

> *Not: Resmi bir İTÜ Bilgi İşlem Daire Başkanlığı ürünü değildir; topluluk tarafından geliştirilmiş açık kaynaklı bir araçtır.*

---

## Özellikler

### İTÜ Ninova (`ninova.itu.edu.tr`)
- Aktif dönem derslerini listeleme (`ninova_list_courses`)
- Genel ve ders bazlı duyuruları çekme (`ninova_get_announcements`)
- Ödev listesi, son teslim tarihleri ve ödev detaylarını görüntüleme (`ninova_list_assignments`, `ninova_get_assignment_detail`)
- Sınıf Dosyaları (`SinifDosyalari`) ve Ders Dosyaları (`DersDosyalari`) klasörlerinde gezinme (`ninova_list_files`)
- PDF, PPTX, DOCX, ZIP dosyalarını yerel diske (`~/Documents/ITU/Ninova/<Ders>/`) indirme (`ninova_download_file`) — ajan indirilen dosyaları doğrudan okuyup özetleyebilir

### İTÜ OBS / Kepler (`obs.itu.edu.tr` — Salt-Okunur)
- Öğrenci profili, bölüm, danışman ve GANO bilgisi (`obs_get_profile`)
- Kayıtlı dersler ve CRN'ler (`obs_get_courses`)
- Haftalık ders programı (`obs_get_schedule`)
- Dönem içi notlar ve transkript (`obs_get_grades`, `obs_get_transcript`)
- **Giriş gerektirmeyen** herkese açık bölüm ders programı arama (`obs_search_course_schedule`, ör. `BLG`, `MAT`, `FIZ`)
- Güvenlik nedeniyle ders ekleme/bırakma gibi hiçbir yazma işlemi **bulunmaz**

### İTÜMail (`@itu.edu.tr` — IMAP & SMTP)
- Klasör ve e-posta listeleme (okunmamış filtresiyle, mesajı okundu işaretlemeden) (`mail_list_folders`, `mail_list_messages`)
- Gönderen, konu, tarih ve metin bazlı arama (`mail_search`)
- E-posta içeriği okuma ve ekleri yerel diske indirme (`mail_read_message`, `mail_download_attachment`)
- **Mail gönderme** (`mail_send`): varsayılan olarak **kapalıdır**. Açıldığında da `confirm=true` verilmeden göndermez; önce önizleme döner

---

## Güvenlik Modeli

- **Şifreler asla düz metin dosyada veya sohbet geçmişinde saklanmaz.**
- macOS'ta doğrudan yerel **Keychain** (`/usr/bin/security`), Windows'ta **Windows Credential Manager**, Linux'ta **SecretService / KWallet** (`keyring` paketi Windows/Linux'ta otomatik kurulur) kullanılır.
- Oturum çerezleri yalnızca `~/.config/itu-mcp/cookies.json` dosyasında `0600` (sadece kullanıcı okuyabilir) izniyle tutulur.
- `girisv3` CAPTCHA veya 2FA isterse araç bunu asla atlatmaya çalışmaz; tarayıcıda giriş yaptıktan sonra `itu-mcp import-cookies` ile oturum çerezinizi aktarabilirsiniz.
- `mail_send` içindeki `confirm` değerini kullanıcı değil, ajan verir. Bu yüzden mail gönderme yalnızca siz `--enable-mail-send` ile açarsanız kullanılabilir.
- Güvenlik kuralları MCP `instructions` alanıyla her istemciye gönderilir. Kurallara uymak yine de ajana bağlıdır; ajanınızın araç onayı ayarlarını açık tutun.

---

## Kurulum

Python 3.10 veya üstü gerekir.

### 1. Kur ve Aracına Ekle

**macOS / Linux:**

```bash
git clone https://github.com/ozbekci/itu-antigravity.git itu-mcp
cd itu-mcp
./scripts/install.sh claude-code
```

**Windows (PowerShell):**

```powershell
git clone https://github.com/ozbekci/itu-antigravity.git itu-mcp
cd itu-mcp
powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1 claude-code
```

`claude-code` yerine aşağıdakilerden birini veya birkaçını yazabilirsiniz:

| Ad | Araç | Yazılan yer |
| --- | --- | --- |
| `claude-code` | Claude Code | `claude mcp add --scope user` |
| `claude-desktop` | Claude Desktop | `claude_desktop_config.json` |
| `cursor` | Cursor | `~/.cursor/mcp.json` |
| `vscode` | VS Code | Kullanıcı profilindeki `mcp.json` |
| `codex` | Codex | `~/.codex/config.toml` |
| `antigravity` | Antigravity | `~/.gemini/config/plugins/itu/` |

Sonradan araç eklemek için:

```bash
.venv/bin/itu-mcp install cursor codex
```

Diğer ayarlarınız korunur ve değişen ayar dosyasının önceki hali `.bak` olarak saklanır. Ekledikten sonra aracı yeniden başlatın.

### 2. Listede Olmayan Araçlar

Çoğu MCP istemcisi `mcpServers` biçimini kabul eder. Kendi yolunuzla hazır ayarı almak için:

```bash
.venv/bin/itu-mcp config
```

```json
{
  "mcpServers": {
    "itu-campus": {
      "command": "/tam/yol/itu-mcp/.venv/bin/itu-mcp",
      "args": []
    }
  }
}
```

Sunucu bilgisayarınızda çalışır. Yalnızca uzak (HTTP) MCP sunucusu kabul eden web ve mobil uygulamalar desteklenmez.

### 3. İTÜ Hesabını Kaydet (Tek Seferlik)

Şifre ekranda görünmez ve doğrudan Keychain / Windows Credential Manager'a kaydedilir:

```bash
# macOS / Linux:
.venv/bin/itu-mcp login
.venv/bin/itu-mcp test

# Windows (PowerShell):
.\.venv\Scripts\itu-mcp.exe login
.\.venv\Scripts\itu-mcp.exe test
```

### Mail Göndermeyi Açma (Opsiyonel)

```bash
.venv/bin/itu-mcp install claude-code --enable-mail-send
```

Kapatmak için aynı komutu `--enable-mail-send` olmadan çalıştırın.

### itu-antigravity'den Geçiş

Kurulum betiğini yeniden çalıştırın. Kayıtlı girişiniz ve çerezleriniz çalışmaya devam eder, `itu-antigravity` komutu da `itu-mcp` ile aynı işi yapar. Mail gönderme artık varsayılan olarak kapalıdır.

---

## CLI Komutları

```bash
itu-mcp install <araç...>                # Sunucuyu yapay zeka araçlarına ekle
itu-mcp config                           # Diğer istemciler için JSON ayarını yazdır
itu-mcp login                            # İTÜ bilgilerini Keychain'e kaydet
itu-mcp status                           # Hesap ve önbellek durumunu göster
itu-mcp test --service all               # Mail + Ninova + OBS bağlantısını test et
itu-mcp test --service mail              # Sadece İTÜMail'i test et
itu-mcp import-cookies --domain ninova.itu.edu.tr  # 2FA/CAPTCHA durumunda çerez aktar
itu-mcp debug ninova                     # Ninova HTML yanıtını incele
itu-mcp debug obs /api/ogrenci/bilgi     # OBS/Kepler API yanıtını incele
itu-mcp logout                           # Kayıtlı bilgileri ve çerezleri sil
itu-mcp mcp                              # stdio sunucusunu elle başlat
```

---

## Proje Yapısı

```text
├── scripts/
│   ├── install.sh          # macOS / Linux kurulum betiği
│   └── install.ps1         # Windows (PowerShell) kurulum betiği
├── pyproject.toml          # Python paket tanımı
├── src/itu_mcp/
│   ├── server.py           # Saf Python MCP (JSON-RPC 2.0 stdio) sunucusu
│   ├── clients.py          # Yapay zeka araçlarına kurulum
│   ├── cli.py              # Komut satırı arayüzü
│   ├── auth.py             # Keychain + girisv3 SSO + çerez yönetimi
│   ├── config.py           # Endpoint'ler ve güvenli dosya yolu yardımcıları
│   ├── mail.py             # IMAP / SMTP İTÜMail istemcisi
│   ├── ninova.py           # Ninova HTML parser ve dosya indirici
│   ├── obs.py              # OBS / Kepler salt-okunur istemcisi
│   └── antigravity/        # Antigravity eklenti dosyaları (manifest, kurallar, skill)
└── tests/                  # Birim testleri
```

---

## Ortam Değişkenleri (Opsiyonel)

| Değişken | Varsayılan | Açıklama |
| --- | --- | --- |
| `ITU_DOWNLOAD_DIR` | `~/Documents/ITU` | Ninova ve Mail dosyalarının indirileceği ana klasör |
| `ITU_CONFIG_DIR` | `~/.config/itu-mcp` (varsa eski `~/.config/itu-antigravity`) | Profil ve çerez önbellek klasörü |
| `ITU_ENABLE_MAIL_SEND` | kapalı | `1` ise ajanlar `mail_send` kullanabilir |
| `ITU_IMAP_HOST` / `ITU_IMAP_PORT` | `imap.itu.edu.tr` / `993` | İTÜ IMAP sunucusu |
| `ITU_SMTP_HOST` / `ITU_SMTP_PORT` | `smtp.itu.edu.tr` / `587` | İTÜ SMTP sunucusu |

---

## Geliştirme ve Test

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

## Lisans

[MIT](LICENSE)
