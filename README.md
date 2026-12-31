# Gırgır

[Türkçe](#türkçe) | [English](#english)

<p align="center">
  <img src="docs/demo_wipe.gif" alt="Gırgır Before / After Backscatter Cleaning Demo" height="290" />
  &nbsp;
  <img src="docs/demo_scorpion_wipe.gif" alt="Gırgır Before / After Scorpionfish Demo" height="290" />
</p>

| Öncesi / Before | Sonrası / After (Gırgır) |
| :---: | :---: |
| <a href="docs/demo_before.jpg"><img src="docs/demo_before.jpg" alt="Before Gırgır" width="420" /></a> | <a href="docs/demo_after.jpg"><img src="docs/demo_after.jpg" alt="After Gırgır" width="420" /></a> |
| <a href="docs/demo_scorpion_before.jpg"><img src="docs/demo_scorpion_before.jpg" alt="Scorpionfish Before Gırgır" width="420" /></a> | <a href="docs/demo_scorpion_after.jpg"><img src="docs/demo_scorpion_after.jpg" alt="Scorpionfish After Gırgır" width="420" /></a> |

<p align="center"><sub>Fotoğraflar / Photos: © Hakkı Alp Tekin — Gırgır ile temizlendi / Cleaned with Gırgır</sub></p>

---

## Türkçe

Sualtı fotoğrafçıları için ücretsiz, açık kaynaklı ve tamamen kendi bilgisayarınızda çalışan **backscatter (askıda partikül ve flaş yansıması) temizleme uygulaması**.

Varsayılan dil **Türkçe (`TR`)** olarak açılır; sağ üstteki **`TR | EN`** düğmesiyle tek tıkla İngilizceye geçebilirsiniz.

### Öne Çıkanlar
- **Akıllı Partikül Tespiti:** İnce tozdan büyük bulanık lekelere (bokeh) kadar partikülleri seçer; mercan, batık ve doğal su dokusunu korur. **İnce Silt**, **Dengeli** ve **Büyük Bokeh** profilleriyle tek tıkla başlayabilirsiniz.
- **Tek Tıkla Özne Koruması:** Ön ve arka plandaki özneleri (ör. kaplumbağa ve arkasındaki dalgıç) pencereyi dondurmadan otomatik korur. Koruma maskesini silmeden **`Shift + P`** ile açıp kapatabilir veya **`Shift + I`** ile ters çevirip ikinci turda yalnızca özneyi temizleyebilirsiniz.
- **Partikül Seç — Damlalık (`I`):** Bir lekeye tıklayarak benzer tüm noktaları seçin; **`Shift + Tık`** ile balık beneği, kum veya kabarcıkları hariç tutun.
- **Hızlı Yapay Zeka Onarımı:** Küçük lekeleri anında temizler, büyük bulanık lekeleri ise doğal su dokusunu koruyarak pürüzsüz onarır. Uyumlu Windows ekran kartlarında otomatik hızlanır; seçilmeyen alanlara hiç dokunulmaz.
- **2. Tur Temizleme ve İnce Rötuş:** Orijinal fotoğrafı kaybetmeden ikinci temizleme turuna geçin. **Leke Bul (`V`)** ile gözden kaçan noktaları fark edin, **Leke Düzelt (`T`)** ve **Orijinali Geri Getir (`R`)** fırçalarıyla son dokunuşları yapın.
- **16-bit ve Lightroom Hazır:** 16-bit TIFF, PNG, JPEG, WebP, AVIF, BMP ve JPEG 2000 dosyalarını renk profili ve fotoğraf bilgileri korunarak açıp kaydeder. **Lightroom "Edit In → Gırgır"** geri kaydetme (`Ctrl + S`) ve **Son Açılanlar** listesini destekler.
- **Gizlilik Odaklı ve İsteğe Bağlı Paylaşım:** Her şey bilgisayarınızda çalışır. İsterseniz ücretsiz yapay zeka modelini geliştirmeye yardımcı olmak için küçültülmüş kopyaları (GPS ve kamera bilgileri silinerek, anonim veya **Teşekkürler** listesinde isimli) paylaşabilirsiniz.

### Kurulum

#### Windows
Ek program veya Python kurmanıza gerek yoktur:
1. **[Releases (Sürümler)](../../releases/latest)** sayfasından **`Girgir-Setup.exe`** dosyasını indirin ve kurun. *(Windows SmartScreen uyarısında **"Ek bilgi → Yine de çalıştır"** diyebilirsiniz.)*
2. İlk açılışta sağ paneldeki **"LaMa Modelini İndir (~208 MB)"** düğmesine bir kez tıklayın. Model yalnızca bir kez indirilir ve sonraki güncellemelerde korunur.
3. Kurulumsuz kullanım için Releases sayfasında **`Girgir-v<sürüm>-Windows-Portable.zip`** de bulunur.

Yeni bir sürüm çıktığında sağ panelde bildirim görünür; **Şimdi Güncelle** ile uygulama içinden tek tıkla güncellenir.

#### macOS Apple Silicon (Beta)
> macOS Apple Silicon (M1/M2/M3/M4, macOS 12+) sürümü **Beta** aşamasındadır ve henüz Apple imzalı değildir.

1. **[Releases (Sürümler)](../../releases/latest)** sayfasından **`Girgir-v<sürüm>-macOS-arm64-Beta.dmg`** dosyasını indirin ve **`Girgir.app`** uygulamasını **`Applications`** klasörüne sürükleyin.
2. Gatekeeper ilk açılışta uyarı verirse Terminal'de bir kez çalıştırın:
   ```bash
   xattr -cr /Applications/Girgir.app
   ```
   *(Alternatif: **Sistem Ayarları → Gizlilik ve Güvenlik → Yine de Aç**.)*
3. İlk açılışta **"LaMa Modelini İndir (~208 MB)"** düğmesine bir kez tıklayın. *(Uygulama içi otomatik güncelleme şimdilik Windows'a özeldir.)*

### Hızlı Kullanım

1. **Fotoğrafı açın:** Sürükleyip bırakın, **`Ctrl + O`** kullanın, **Son Açılanlar** listesinden seçin veya **Birlikte Aç / Lightroom Edit In** ile gönderin.
2. **Maskeyi hazırlayın:** Bir sahne profili (**İnce Silt / Dengeli / Büyük Bokeh**) seçin, **Hassasiyet** ayarını düzenleyin veya **Partikül Seç (`I`)** kullanın. Turuncu/kırmızı mercanlarda **`O`** ile maske rengini değiştirin; tek bir yanlış lekeyi **`Alt + Tık`** ile çıkarın.
3. **Özneyi koruyun:** **Özneyi Koru (`S`)**, **Koruma Kementi (`L`)** veya **Koruma Fırçası (`P`)** ile önemli detayları işaretleyin.
4. **Temizleyin ve rötuşlayın:** **Temizle** düğmesine basın ve **Karşılaştır** / **Yan Yana** görünümünde inceleyin. İsterseniz **2. Tur Temizle** + **`Shift + I`** ile temiz suyu kilitleyip özne üzerindeki lekeleri ayrı temizleyin. **Leke Bul (`V`)**, **Leke Düzelt (`T`)** ve **Orijinali Geri Getir (`R`)** ile bitirin.
5. **Kaydedin:** **`Ctrl + S`** ile kaydedin (Lightroom `-Edit` dosyalarında kutu işaretliyken orijinal dosyanın üzerine güvenle kaydeder; **`Ctrl + Shift + S`** her zaman Farklı Kaydet açar).

### Araçlar ve Kısayollar

| Tuş / Kontrol | İşlev |
| :--- | :--- |
| `I` | **Partikül Seç (Damlalık)** — benzer tüm lekeleri otomatik seçer |
| `Shift + Tık` (`I` ile) | **Hariç Tutma Damlalığı** — balık beneği, kum veya kabarcığı dışlar |
| `Alt + Tık` (`I` ile) | Tam tıklanan pikseli örnekler |
| `S` | **Özneyi Koru** — ön ve arka plandaki özneleri otomatik korur |
| `Shift + P` | Koruma maskesini silmeden aç / kapat *(maske yoksa Özneyi Koru çalıştırır)* |
| `Shift + I` | Koruma maskesini ters çevir *(suyu kilitleyip yalnızca özneyi temizler)* |
| `P` | **Koruma Fırçası** — göz, mercan ve batık detaylarını korur |
| `L` | **Koruma Kementi** — tıklayarak çokgen veya sürükleyerek serbest çizim (`Enter`/çift tık kapat, `Backspace` geri, `Esc` iptal) |
| `A` / `E` | **Ekleme Fırçası** (kırmızı) / **Silgi** |
| `Alt + Tık` (Maskede) | Tek tıkla lekeyi maskeden çıkarır |
| `O` | Maske rengini değiştirir (Kırmızı / Cyan / Neon Yeşil / Siyah-Beyaz) |
| `V` | **Leke Bul** — gözden kaçan noktaları görünür kılan kontrast önizlemesi |
| `T` / `R` | **Leke Düzelt** (anında onarım) / **Orijinali Geri Getir** |
| `M` | Maske / Karşılaştır geçişi *(Yan Yana görünüm alt çubuktan seçilir)* |
| `Boşluk` / `H` | Görüntüyü kaydır *(`%150+` yakınlaştırmada sağ üstteki küçük haritayı kullanabilirsiniz)* |
| `[` / `]` · `Ctrl + Tekerlek` | Fırça boyutunu değiştir |
| `Shift + [` / `Shift + ]` | Fırça sertliğini / yumuşatmasını değiştir (`T` / `R`) |
| `Ctrl + Z` / `Ctrl + Y` | Geri al / Yinele |
| `Ctrl + O` / `Ctrl + S` / `Ctrl + Shift + S` | Fotoğraf aç / Kaydet / Farklı Kaydet |
| `Ctrl + 0` / `Ctrl + 1` *(veya `0` / `1`)* | Ekrana sığdır / %100 yakınlaştır |
| `\` (basılı tut) | Orijinal fotoğrafa göz at |
| `?` | Uygulama içi Yardım penceresini aç |

### Yol Haritası
- **Yapay Zeka Destekli Partikül Tespiti:** Topluluktan paylaşılan gerçek fotoğraflarla eğitilmiş daha isabetli tespit modeli.
- **Toplu İşlem:** Bir dalış günündeki birden fazla fotoğrafı sıraya alıp art arda temizleme.
- **Apple İmzalı macOS Sürümü:** Gatekeeper uyarısı olmadan kurulum.
- **Lightroom Eklentisi ve Daha Geniş GPU Desteği:** Doğrudan *"Gırgır ile Düzenle"* menüsü ve macOS/Linux donanım hızlandırması.

### Kaynak Koddan Çalıştırma

```powershell
python -m venv .venv
.\.venv\Scripts\pip.exe install -r requirements.txt
.\Baslat.bat
```

Testleri çalıştırmak için:

```powershell
$env:PYTHONPATH = "src"
.\.venv\Scripts\pytest.exe -v
```

### Lisans
- **Gırgır:** MIT Lisansı — © 2026 **Hakkı Alp Tekin** — [`LICENSE`](LICENSE).
- **Yapay Zeka Modelleri:** `u2netp.onnx` (U²-Net) ve isteğe bağlı `lama_fp32.onnx` (LaMa) **Apache 2.0** lisanslıdır. Ayrıntılar: [`THIRD_PARTY_LICENSES.md`](THIRD_PARTY_LICENSES.md).

---

## English

A free, open-source **backscatter cleaner** for underwater photographers that runs 100% locally on your computer.

The default interface language is **Turkish (`TR`)**; click **`TR | EN`** in the top-right corner at any time to switch to **English**.

### Highlights
- **Smart Backscatter Detection:** Picks up everything from fine silt to large soft bokeh while leaving coral, wrecks, and natural water grain alone. Start in one click with **Fine Silt**, **Balanced**, or **Large Bokeh** presets.
- **1-Click Subject Protection:** Automatically protects both foreground and background subjects (like a turtle and a diver behind it) without freezing the app. Toggle protection on/off without deleting your mask (**`Shift + P`**), or invert it (**`Shift + I`**) to clean only the subject on a 2nd pass.
- **Pick Spot Eyedropper (`I`):** Click one speck to highlight similar spots across the photo, and **`Shift + Click`** fish spots, sand, or bubbles to exclude them.
- **Fast Hybrid AI Cleaning:** Cleans small specks instantly and blends larger bokeh naturally with optional GPU acceleration on Windows. Unmasked pixels remain completely untouched.
- **2-Pass Cleaning & Quick Retouching:** Run a 2nd pass without losing the original photo for Compare/Restore. Reveal missed specks with **Speck Finder (`V`)**, and polish leftovers directly with **Touch-Up (`T`)** and **Restore (`R`)**.
- **Lightroom & 16-Bit Ready:** Supports 16-bit TIFF, PNG, JPEG, WebP, AVIF, BMP, and JPEG 2000 while keeping color profiles and photo metadata intact — including direct **Lightroom "Edit In → Gırgır"** save-back (`Ctrl + S`) and a **Recent Photos** menu.
- **Privacy-First & Optional Training Sharing:** Everything runs locally on your computer. Optionally share resized copies (with GPS & camera info removed locally, either anonymous or credited on the **Thanks** tab) to help train a free future AI detector.

### Installation

#### Windows
No Python or extra tools required:
1. Download **`Girgir-Setup.exe`** from the **[Releases](../../releases/latest)** page and run it. *(If SmartScreen pops up, click **"More info → Run anyway"**.)*
2. On first launch, click **"Download LaMa Model (~208 MB)"** once in the right panel. It downloads once and is kept across future updates.
3. Prefer no install? Grab **`Girgir-v<ver>-Windows-Portable.zip`** from the same page.

When a new version is available, Gırgır notifies you in the right panel — click **Update Now** for a 1-click in-app update.

#### macOS Apple Silicon (Beta)
> The macOS Apple Silicon (M1/M2/M3/M4, macOS 12+) build is currently in **Beta** and unsigned.

1. Download **`Girgir-v<ver>-macOS-arm64-Beta.dmg`** from the **[Releases](../../releases/latest)** page and drag **`Girgir.app`** into **`Applications`**.
2. If Gatekeeper blocks first launch, run once in Terminal:
   ```bash
   xattr -cr /Applications/Girgir.app
   ```
   *(Or allow it in **System Settings → Privacy & Security → Open Anyway**.)*
3. Click **"Download LaMa Model (~208 MB)"** once in the right panel. *(1-click in-app updates are Windows-only for now.)*

### Quick Workflow

1. **Open a photo:** Drag and drop, press **`Ctrl + O`**, pick from **Recent Photos**, or launch via **Open With / Lightroom Edit In**.
2. **Build the mask:** Choose a preset (**Fine Silt / Balanced / Large Bokeh**), adjust **Sensitivity**, or use **Pick Spot (`I`)**. Press **`O`** to change mask color on warm corals, or **`Alt + Click`** to drop a single unwanted spot.
3. **Protect your subject:** Use **Auto-Protect (`S`)**, **Lasso Protect (`L`)**, or **Protect Brush (`P`)**.
4. **Clean & refine:** Click **Clean Backscatter** and review in **Compare** or **2-Up**. For a second pass on the subject, click **2nd Pass** and press **`Shift + I`**. Finish with **Speck Finder (`V`)**, **Touch-Up (`T`)**, and **Restore (`R`)**.
5. **Save:** Press **`Ctrl + S`** to save (updates Lightroom `-Edit` files in place when checked; **`Ctrl + Shift + S`** always opens Save As).

### Tools & Shortcuts

| Key / Control | Action |
| :--- | :--- |
| `I` | **Pick Spot (Eyedropper)** — select all similar specks |
| `Shift + Click` (with `I`) | **Exclude Spot** — ignore fish spots, sand, or bubbles |
| `Alt + Click` (with `I`) | Sample the exact pixel under the cursor |
| `S` | **Auto-Protect Subject** — protect foreground & background subjects |
| `Shift + P` | Toggle protect mask on / off without deleting *(runs Auto-Protect if empty)* |
| `Shift + I` | Invert protect mask *(lock clean water and clean only the subject)* |
| `P` | **Protect Brush** — keep eyes, coral, and wreck details untouched |
| `L` | **Lasso Protect** — click for polygon or drag freehand (`Enter`/double-click close, `Backspace` undo, `Esc` cancel) |
| `A` / `E` | **Add Brush** (red) / **Eraser** |
| `Alt + Click` (in Mask) | Remove a single masked blob in one click |
| `O` | Cycle mask color (Red / Cyan / Neon Green / B&W) |
| `V` | **Speck Finder** — high-contrast preview to spot missed specks |
| `T` / `R` | **Touch-Up** (instant heal) / **Restore Original** |
| `M` | Toggle Mask / Compare view *(choose 2-Up from the bottom bar)* |
| `Space` / `H` | Pan canvas *(a corner minimap appears at `>= 150%` zoom)* |
| `[` / `]` · `Ctrl + Scroll` | Change brush size |
| `Shift + [` / `Shift + ]` | Change brush hardness / feather (`T` / `R`) |
| `Ctrl + Z` / `Ctrl + Y` | Undo / Redo |
| `Ctrl + O` / `Ctrl + S` / `Ctrl + Shift + S` | Open / Save / Save As |
| `Ctrl + 0` / `Ctrl + 1` *(or `0` / `1`)* | Fit to screen / 100% zoom |
| `\` (hold) | Peek at original photo |
| `?` | Open in-app Help guide |

### Roadmap
- **AI Backscatter Detector:** Train a dedicated detector on community-shared underwater photos for even fewer manual tweaks.
- **Batch Processing:** Clean and export a whole dive trip's queue automatically.
- **Signed macOS Build:** Smooth installation without Gatekeeper prompts.
- **Lightroom Plugin & Broader GPU Support:** Direct *"Edit in Gırgır"* integration plus macOS/Linux acceleration.

### Running from Source

```powershell
python -m venv .venv
.\.venv\Scripts\pip.exe install -r requirements.txt
.\Baslat.bat
```

To run the tests:

```powershell
$env:PYTHONPATH = "src"
.\.venv\Scripts\pytest.exe -v
```

### License
- **Gırgır:** MIT License — © 2026 **Hakkı Alp Tekin** — [`LICENSE`](LICENSE).
- **AI Models:** Bundled `u2netp.onnx` (U²-Net) and optional `lama_fp32.onnx` (LaMa) are licensed under **Apache 2.0**. See [`THIRD_PARTY_LICENSES.md`](THIRD_PARTY_LICENSES.md).
