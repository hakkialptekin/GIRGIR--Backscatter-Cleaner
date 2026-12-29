# Gırgır

[Türkçe](#türkçe) | [English](#english)

---

## Türkçe

Sualtı fotoğrafçıları için geliştirilmiş, ücretsiz, açık kaynaklı ve tamamen kendi bilgisayarınızda çalışan **backscatter (askıda partikül ve flaş yansıması) temizleme uygulaması**.

Varsayılan arayüz dili **Türkçe (`TR`)** olarak açılır; sağ üst köşedeki **`TR | EN`** düğmesiyle tek tıkla İngilizceye geçebilirsiniz.

### Özellikler
- **Çok Ölçekli Backscatter Tespiti:** 3 ölçekli gölge-dengelemeli yerel medyan filtresi, yoğun partikül için iki aşamalı kurtarma, kırmızı kanal sualtı SNR birleştirmesi, otomatik flaş tonu kalibrasyonu, kenar/çizgi bastırma ve dönmeye duyarsız şekil filtreleriyle ince tozdan büyük bulanık lekelere kadar partikülleri ayırır; batık, mercan ve yüksek ISO dokusunu korur.
- **Tek Tıkla Özneyi Koru (`S`):** Uygulamayla birlikte gelen `u2netp.onnx` (~4,4 MB, Apache-2.0) modeli, deniz canlıları ve dalgıçların üzerinde CPU'da yaklaşık 350 ms içinde düzenlenebilir yeşil koruma maskesi oluşturur; gerekirse Silgi (`E`) veya Geri Al (`Ctrl + Z`) ile inceltilebilir.
- **Partikül Seç — Damlalık (`I`):** Tek bir backscatter noktasına tıklayarak karedeki benzer tüm lekeleri otomatik seçer ve eşleşme toleransıyla ince ayar yapmanıza olanak tanır.
- **Hibrit Hızlı Yapay Zeka Onarımı (`lama_fp32.onnx` + Telea):** Küçük lekeler ve düz su arka planlarında hızlı dar-kırpma Telea + yerel ISO gren eşleştirmesi, büyük yumuşak lekeler ve dokulu arka planlarda `512×512` LaMa yapay zeka onarımı kullanır; maskelenmemiş pikseller birebir orijinal kalır.
- **16-bit Renk ve Geniş Format Desteği:** 16-bit TIFF, PNG, JPEG (`jpg`/`jpeg`/`jpe`/`jfif`), WebP, AVIF, BMP ve JPEG 2000 (`jp2`/`j2k`) formatlarında ICC renk profilini ve EXIF verilerini korur; Lightroom Classic Harici Düzenleyici (`clean_inplace.bat`) ile doğrudan çalışır.
- **Otomatik Güncelleme Kontrolü ve İsteğe Bağlı Eğitim Katkısı:** Yeni sürüm çıktığında uygulama içinde bildirir. İsterseniz kendi düzenlemelerinizi veya başka yazılımlarda temizlediğiniz öncesi/sonrası çiftlerini (**Geliştirmeye Destek Ol**) anonim olarak ya da fotoğraf sahibi/telif bilgisi (`Artist`, `Copyright`, `CameraOwnerName`) korunarak gelecekteki yapay zeka modelini eğitmek üzere paylaşabilirsiniz. Paylaşılan kopyalar en fazla 2400 px boyutuna küçültülür, GPS ve kamera teknik verileri yerel olarak silinir; görüntüler yalnızca Gırgır'ı geliştirmek için kullanılır ve yayınlanmaz.

### Kurulum ve Güncelleme (Windows)

Python, komut satırı veya ek araç kurmanıza gerek yoktur:

1. **[Releases (Sürümler)](../../releases/latest)** sayfasından **`Girgir-Setup.exe`** dosyasını indirin.
2. Kurulumu çalıştırıp **İleri → Kur** adımlarını tamamlayın. *(İmzasız açık kaynaklı uygulamalarda Windows ilk açılışta SmartScreen uyarısı gösterebilir; **"Ek bilgi → Yine de çalıştır"** seçeneğiyle devam edebilirsiniz.)*
3. **Gırgır**, masaüstünüzde ve Windows Başlat menüsünde normal bir masaüstü uygulaması olarak eklenir; tarayıcı sekmesi veya siyah komut penceresi olmadan kendi penceresinde açılır.
4. İlk açılışta sağ paneldeki **"LaMa Modelini İndir (~208 MB)"** düğmesine bir kez basın. Model bilgisayarınıza bir kez indirilir ve sonraki güncellemelerde korunur.

*(Kurulumsuz taşınabilir sürüm için Releases sayfasında **`Girgir-v<sürüm>-Windows-Portable.zip`** arşivi de sunulur.)*

**Güncelleme:** Yeni bir sürüm yayınlandığında Gırgır sağ panelde bildirim gösterir. **Güncellemeyi İndir** ile yeni `Girgir-Setup.exe` kurulumunu çalıştırmanız yeterlidir; mevcut kurulumun üzerine temizce güncellenir ve indirdiğiniz yapay zeka modelleri aynen korunur.

### Kullanım

1. Sualtı fotoğrafınızı (16-bit TIFF, PNG, JPEG, WebP, AVIF, BMP veya JPEG 2000) pencereye sürükleyip bırakın.
2. **İki temizleme yöntemi:**
   - **Otomatik tespit:** Kırmızı maskeyi inceleyin ve gerekirse **Hassasiyet** sürgüsünü ayarlayın.
   - **Damlalık (`I` — Partikül Seç):** Bir backscatter noktasına tıklayın; benzer tüm noktalar otomatik işaretlenir. **Eşleşme Toleransı** ile kapsamı ayarlayın.
3. Balık gözü, mercan veya batık gibi alanları korumak için **Özneyi Koru (`S`)** ile tek tıkta otomatik maske oluşturun ya da **Koru (`P`)** yeşil fırçasıyla boyayın.
4. **Temizle** (veya **Eşleşenleri Temizle**) düğmesine basın, ortadaki ayırıcı çizgiyi sürükleyerek **Öncesi / Sonrası** karşılaştırın ve **Kaydet** ile dışa aktarın. Memnun kalmazsanız **Geri Al** ile maskeye dönebilirsiniz.
5. *(İsteğe bağlı)* Dışa aktarma sonrası açılan pencereden veya üst çubuktaki **Geliştirmeye Destek Ol** bölümünden, gizlilik tercihinizi (anonim veya telif bilgisi korunarak **Teşekkürler** listesinde görünme) seçerek yapay zeka eğitimine katkıda bulunabilirsiniz.

### Klavye Kısayolları

| Tuş | İşlev |
| :--- | :--- |
| `S` | Özneyi Koru (yerleşik U²-Net modeli ile otomatik yeşil koruma maskesi) |
| `I` | Partikül Seç (damlalık — benzer tüm lekeleri işaretle) |
| `M` | Maskeyi Düzenle / Karşılaştır geçişi |
| `Boşluk` / `H` | Görüntüyü kaydır |
| `P` | Koruma Fırçası (yeşil — batık, balık gözü ve mercanı koru) |
| `A` | Ekleme Fırçası (kırmızı — gözden kaçan lekeleri ekle) |
| `E` | Silgi (elle yapılan fırça boyamalarını sil) |
| `[` / `]` | Fırça boyutunu küçült / büyüt |
| `Ctrl + Z` | Son fırça darbesini geri al |
| `\` (basılı tut) | Orijinal fotoğrafa göz at |
| `0` / `1` | Ekrana sığdır / %100 yakınlaştır |

### Yol Haritası

**Kısa Vade**
- **Makine Öğrenmesi Destekli Backscatter Tespit Modeli (`ONNX`):** Topluluk tarafından paylaşılan gerçek öncesi/sonrası sualtı fotoğraflarıyla hafif bir segmentasyon modeli eğiterek batık, mercan, kabarcık ve balık gözlerini partikülden çok daha az ayarla ayırmak.
- **Toplu İşlem (Batch) Kuyruğu:** Bir dalış günündeki birden fazla fotoğrafı sıraya ekleyip art arda temizleme ve dışa aktarma.
- **macOS Kurulum Paketi (`.dmg`):** GitHub Actions üzerinden macOS kullanıcıları için yerel derleme ve kurulum paketi.

**Orta ve Uzun Vade**
- **Adobe Lightroom Classic Eklentisi:** Sağ tıkla doğrudan *"Gırgır ile Düzenle"* entegrasyonu ve otomatik yığınlama.
- **GPU Hızlandırma (DirectML / CUDA / CoreML):** Desteklenen ekran kartlarında LaMa onarımını ve tespit aşamasını hızlandırma.
- **Uçtan Uca Optik Geri Kazanım (Araştırma):** Mercan ve ince doku üzerindeki yarı saydam büyük bulanık lekeleri (bokeh) maskeleyip yeniden üretmek yerine altındaki gerçek dokuyu koruyarak temizleyen sinir ağı modelleri.

### Kaynak Koddan Çalıştırma ve Geliştirme

```powershell
python -m venv .venv
.\.venv\Scripts\pip.exe install -r requirements.txt
.\Baslat.bat
```

Otomatik testleri çalıştırmak için:

```powershell
$env:PYTHONPATH = "src"
.\.venv\Scripts\pytest.exe -v
```

**Yeni Sürüm Yayınlama (Geliştirici):** `v` ile başlayan bir etiket (ör. `v0.3.0`) oluşturup GitHub'da yeni bir Release yayınladığınızda, GitHub Actions ([`.github/workflows/release.yml`](.github/workflows/release.yml)) tüm testleri çalıştırır; **`Girgir-Setup.exe`** (Inno Setup) ve **`Girgir-v<sürüm>-Windows-Portable.zip`** dosyalarını otomatik olarak derleyip Release sayfasına ekler.

### Lisans
- **Gırgır:** MIT Lisansı — © 2026 **Hakkı Alp Tekin** — ayrıntılar için [`LICENSE`](LICENSE).
- **Üçüncü Parti Modeller ve Kütüphaneler:** Uygulamayla gelen **`u2netp.onnx`** (U²-Net, Xuebin Qin vd. / `rembg` ONNX) ve isteğe bağlı **`lama_fp32.onnx`** (LaMa, Samsung AI Center / Carve ONNX) modelleri **Apache License 2.0** kapsamındadır. Tüm bildirimler ve lisans metni [`THIRD_PARTY_LICENSES.md`](THIRD_PARTY_LICENSES.md) dosyasındadır.

---

## English

A free, open-source **backscatter (suspended particulates and strobe reflections) cleaner** for underwater photographers that runs 100% locally on your computer.

The default interface language is **Turkish (`TR`)**; click **`TR | EN`** in the top-right corner at any time to switch to **English**.

### Features
- **Multi-Scale Backscatter Detection:** Combines a 3-scale shadow-lifted local median filter, conditional 2-pass dense-snow recovery, red-channel underwater SNR fusion, auto-calibrated strobe tint, ridge suppression, and rotation-invariant shape filtering to isolate fine silt through large soft bokeh while preserving wrecks, coral, and high-ISO grain.
- **One-Click Auto-Protect Subject (`S`):** Ships with `u2netp.onnx` (~4.4 MB, Apache-2.0) to generate an editable green Protect mask over marine animals and divers in ~350 ms on CPU — refine anytime with Eraser (`E`) or Undo (`Ctrl + Z`).
- **Pick Spot — Eyedropper (`I`):** Click a single backscatter speck to automatically match all similar spots across the frame and fine-tune coverage with the Match Tolerance slider.
- **Hybrid Fast AI Healing (`lama_fp32.onnx` + Telea):** Uses tight-crop Telea with local ISO grain matching for small specks and smooth water, and native `512×512` LaMa AI inpainting for large soft bokeh and textured backgrounds; unmasked pixels remain bit-for-bit untouched.
- **16-Bit Color & Broad Format Support:** Preserves 16-bit depth, ICC color profiles, and EXIF metadata across TIFF, PNG, JPEG (`jpg`/`jpeg`/`jpe`/`jfif`), WebP, AVIF, BMP, and JPEG 2000 (`jp2`/`j2k`), with Lightroom Classic External Editor support (`clean_inplace.bat`).
- **Built-In Update Checker & Optional Training Contribution:** Notifies you inside the app when a newer release is available. Optionally share your edits or external before/after pairs (**Support Development**) either completely anonymously or while preserving photographer owner/copyright tags (`Artist`, `Copyright`, `CameraOwnerName`) to help train the future AI detector. Shared copies are resized to at most 2400 px with GPS and technical camera metadata stripped locally; images are used strictly to develop Gırgır and are never published.

### Installation & Updates (Windows)

No Python, command line, or extra tools required:

1. Download **`Girgir-Setup.exe`** from the **[Releases](../../releases/latest)** page.
2. Run the installer and follow **Next → Install**. *(On first launch, Windows SmartScreen may show a warning for unsigned open-source apps; click **"More info → Run anyway"** to proceed.)*
3. **Gırgır** installs as a regular desktop application on your Desktop and Start Menu, opening in its own standalone window with no browser tabs or terminal window.
4. On first launch, click **"Download LaMa Model (~208 MB)"** once in the right panel. The model is saved locally and preserved across future updates.

*(A no-install portable archive, **`Girgir-v<ver>-Windows-Portable.zip`**, is also available on the Releases page.)*

**Updates:** When a new release is published, Gırgır displays a banner in the right panel. Click **Download Update** and run the new `Girgir-Setup.exe` — it upgrades cleanly in place while keeping your downloaded AI models intact.

### How to Use

1. Drag and drop your underwater photo (16-bit TIFF, PNG, JPEG, WebP, AVIF, BMP, or JPEG 2000) into the window.
2. **Two cleaning workflows:**
   - **Auto detection:** Review the red mask and adjust **Sensitivity** if needed.
   - **Eyedropper (`I` — Pick Spot):** Click a single backscatter speck to highlight all matching spots automatically, then refine with **Match Tolerance**.
3. Protect fish eyes, coral, or shipwrecks using one-click **Auto-Protect (`S`)** or paint over them with the green **Protect (`P`)** brush.
4. Click **Clean Backscatter** (or **Clean Matched Spots**), drag the divider to compare **Before / After**, and click **Save** to export. If you want to adjust the mask, click **Revert**.
5. *(Optional)* Use the post-export dialog or **Support Development** in the top bar to contribute resized training samples — choose either anonymous upload or keep your copyright credit and appear on the in-app **Thanks** tab.

### Keyboard Shortcuts

| Key | Action |
| :--- | :--- |
| `S` | Auto-Protect Subject (automatic green protect mask via bundled U²-Net) |
| `I` | Pick Spot (eyedropper — highlight all matching spots) |
| `M` | Toggle Edit Mask / Compare view |
| `Space` / `H` | Pan canvas |
| `P` | Protect Brush (green — keep wrecks, fish eyes, and coral) |
| `A` | Add Brush (red — mark missed specks) |
| `E` | Eraser (remove manual brush strokes) |
| `[` / `]` | Decrease / increase brush size |
| `Ctrl + Z` | Undo last brush stroke |
| `\` (hold) | Peek at original photo |
| `0` / `1` | Fit to screen / 100% zoom |

### Roadmap

**Near-Term**
- **ML-Assisted Backscatter Detector (`ONNX`):** Train a lightweight segmentation model on community-contributed real underwater before/after pairs to separate backscatter from wrecks, coral, bubbles, and fish eyes with far less manual tweaking.
- **Batch Processing Queue:** Queue multiple photos from a dive trip for sequential cleaning and export.
- **macOS Installer (`.dmg`):** Automated native macOS builds and installer packages via GitHub Actions.

**Mid & Long-Term**
- **Adobe Lightroom Classic Plugin:** Direct right-click *"Edit in Gırgır"* integration with automatic stacking.
- **GPU Acceleration (DirectML / CUDA / CoreML):** Hardware-accelerated LaMa inpainting and detection on supported GPUs.
- **End-to-End Optical Restoration (Research):** Neural restoration models that subtract translucent large bokeh over coral and fine textures while preserving the underlying real detail instead of inpainting over it.

### Running from Source & Development

```powershell
python -m venv .venv
.\.venv\Scripts\pip.exe install -r requirements.txt
.\Baslat.bat
```

To run the automated test suite:

```powershell
$env:PYTHONPATH = "src"
.\.venv\Scripts\pytest.exe -v
```

**Publishing a New Release (Maintainer):** Push a tag starting with `v` (e.g., `v0.3.0`) or publish a Release on GitHub. GitHub Actions ([`.github/workflows/release.yml`](.github/workflows/release.yml)) automatically runs all tests, builds **`Girgir-Setup.exe`** (Inno Setup) and **`Girgir-v<ver>-Windows-Portable.zip`** with your repo metadata baked in, and attaches both to the Release page.

### License
- **Gırgır:** MIT License — © 2026 **Hakkı Alp Tekin** — see [`LICENSE`](LICENSE).
- **Third-Party Models & Libraries:** Bundled **`u2netp.onnx`** (U²-Net, Xuebin Qin et al. / `rembg` ONNX) and optional **`lama_fp32.onnx`** (LaMa, Samsung AI Center / Carve ONNX) are licensed under **Apache License 2.0**. Full notices and license text are in [`THIRD_PARTY_LICENSES.md`](THIRD_PARTY_LICENSES.md).
