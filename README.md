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

Sualtı fotoğrafçıları için geliştirilmiş, ücretsiz, açık kaynaklı ve tamamen kendi bilgisayarınızda çalışan **backscatter (askıda partikül ve flaş yansıması) temizleme uygulaması**.

Varsayılan arayüz dili **Türkçe (`TR`)** olarak açılır; sağ üst köşedeki **`TR | EN`** düğmesiyle tek tıkla İngilizceye geçebilirsiniz.

### Özellikler
- **Çok Ölçekli Backscatter Tespiti:** 3 ölçekli gölge-dengelemeli yerel medyan filtresi, yoğun partikül için iki aşamalı kurtarma, kırmızı kanal sualtı SNR birleştirmesi, otomatik flaş tonu kalibrasyonu, kenar/çizgi bastırma ve dönmeye duyarsız şekil filtreleriyle ince tozdan büyük bulanık lekelere kadar partikülleri ayırır; batık, mercan ve yüksek ISO dokusunu korur.
- **Maske Renkleri (`O`):** Kırmızı, Camgöbeği (Cyan), Neon Yeşil ve Siyah-Beyaz maske görünümleri arasında geçiş yapın; turuncu/kırmızı mercanlarda ve bulanık suda seçimi netleştirir, 5× Damlalık büyütecine de yansır ve tercihiniz hatırlanır.
- **Çoklu Özne Koruması (`S`), Aç/Kapat (`Shift + P`), Ters Çevir (`Shift + I`), Koruma Kementi (`L`) ve Leke Kaldır (`Alt + Tık`):** Yerleşik `u2netp.onnx` (~4,4 MB, Apache-2.0) modeliyle hem ön plandaki hem arka plandaki özneleri (ör. kaplumbağa ve dalgıç) tek tıkla, pencereyi dondurmadan arka planda koruyun (tespit sırasında fotoğraf alanı grileştirilip canlı durum gösterilir). Koruma maskesini silmeden **`Shift + P`** ile geçici olarak açıp kapatın veya **`Shift + I`** ile ters çevirip yalnızca özne üzerindeki lekeleri temizleyin. **Koruma Kementi (`L`)** ile karmaşık şekilleri çevreleyin ve maskede **`Alt + Tık`** yaparak istenmeyen lekenin tamamını yeşil iz bırakmadan çıkarın.
- **Tek Tıkla Sahne Profilleri ve 2. Tur Temizleme:** *Maske Ayarları*'nın üstündeki **İnce Silt**, **Dengeli** ve **Büyük Bokeh** profilleriyle sahneye uygun ayarları tek tıkla yükleyin. Temizleme sonrası **2. Tur Temizle** ile temizlenmiş görüntüyü yeni bir tespit turuna aktarırken orijinal fotoğrafı **Karşılaştır** ve **Orijinali Geri Getir (`R`)** için koruyun.
- **Partikül Seç — Damlalık (`I`) ve Hariç Tutma (`Shift + Tık`):** Tek bir backscatter noktasına tıklayarak karedeki benzer tüm lekeleri otomatik seçer; `Shift + Tık` ile balık benekleri, kum taneleri veya kabarcıkları hariç tutar, `Alt + Tık` ile en parlak noktaya kaymadan tam tıkladığınız pikseli örnekler.
- **Leke Bul (`V`), Yan Yana Görünüm ve Gezinme Haritası:** Temizleme sonrasında kaydedilen fotoğrafı etkilemeyen yüksek kontrastlı **Leke Bul (`V`)** önizlemesiyle (`4×–32×` kontrast şiddeti) gözden kaçan nokta ve haleleri yakalayın; **Karşılaştır** (sürgülü) yanında eşzamanlı **Yan Yana (2-Up)** görünümünü kullanın; **%150 ve üzeri** yakınlaştırmada sağ üstteki **Gezinme Haritası (Minimap)** üzerinden tıklayıp sürükleyerek gezinin.
- **Fırça Sertliği / Yumuşatma (`Shift + [ / ]`) ile Rötuş (`T` / `R`):** Temizlenen sonuç üzerinde **Leke Düzelt (`T`)** ve **Orijinali Geri Getir (`R`)** fırçalarını `%0–100` yumuşatma/sertlik kontrolü, iç çekirdek imleci ve canlı önizlemeyle kullanın; hem maske hem rötuş düzenlemelerinde `Ctrl + Z` / `Ctrl + Y` (`Ctrl + Shift + Z`) desteklenir.
- **Hibrit Hızlı Yapay Zeka Onarımı (`lama_fp32.onnx` + Telea + DirectML GPU):** Küçük lekeler ve düz suda dar-kırpma Telea + yerel ISO gren eşleştirmesi, büyük bokeh ve dokulu alanlarda `512×512` LaMa yapay zeka onarımı kullanır. Windows'ta `onnxruntime-directml` ile uyumlu GPU'larda otomatik hızlandırma (ve otomatik CPU geçişi) sağlar; maskelenmemiş pikseller birebir orijinal kalır.
- **Gerçek Lightroom "Edit In → Gırgır" Dönüşü & Son Açılanlar:** Büyük 16-bit TIFF dosyaları doğrudan diskten açılır ve **Fotoğraf Aç `▾`** altındaki **Son Açılanlar** listesinde (küçük önizlemeli, en fazla 10 kayıt) saklanır. Doğrudan bir fotoğrafla açıldığında **Orijinal dosyanın üzerine kaydet** seçeneği (`-Edit` dosyalarında otomatik işaretli) ile **`Ctrl + S`** orijinal dosyayı 16-bit derinlik, ICC profili, XMP (`700`), IPTC (`33723`) ve EXIF bilgileri korunarak güvenle günceller; **`Ctrl + Shift + S`** her zaman Farklı Kaydet açar.
- **Yerel Masaüstü Deneyimi ve Geniş Format Desteği:** `pywebview` tabanlı bağımsız pencere, yerel **Aç / Farklı Kaydet** kutuları, **Birlikte Aç → Gırgır**, 16-bit TIFF, PNG, JPEG (`jpg`/`jpeg`/`jpe`/`jfif`), WebP, AVIF, BMP ve JPEG 2000 (`jp2`/`j2k`) desteği.
- **Otomatik Güncelleme Kontrolü ve Çok Turlu ML Eğitim Desteği:** Her açılışta ücretsiz yapay zeka tespit modelini desteklemeye davet eden küçük, kapatılabilir bir bildirim kartı gösterilir. Birden fazla temizleme turu yaptığınızda birleşik maske ile birlikte her turun maskesi ve ara sonucu bellek tamponunda tutulup tek pakette gönderilir; yeni fotoğraf açıldığında veya uygulama kapatıldığında tampon otomatik silinir. Paylaşım penceresi gönderimle birlikte kapanır ve aynı sonucun yanlışlıkla tekrar gönderilmesi engellenir. Paylaşılan kopyalar en fazla 2400 px boyutuna küçültülür, GPS ve kamera teknik verileri bilgisayarınızda silinir; anonim veya telif bilgisi korunarak **Teşekkürler** listesine eklenerek katkı verilebilir.

### Araçlar Rehberi

| Araç / Özellik | Kısayol | Açıklama |
| :--- | :--- | :--- |
| **Kaydır (Pan)** | `H` / `Boşluk` | Yakınlaştırılmış görünümde fotoğrafı serbestçe sürükleyip gezinin. `Koruma Kementi` dahil tüm araçlarda `Boşluk` basılı tutularak geçici olarak kaydırma yapılır. |
| **Partikül Seç (Damlalık)** | `I` | Bir backscatter noktasına tıklayarak renk, parlaklık ve boyuta göre benzer tüm lekeleri otomatik maskeler. **`Shift + Tık`** ile yanlış eşleşenleri (balık beneği, kum, kabarcık) hariç tutar; **`Alt + Tık`** ile en parlak noktaya kaymadan tam tıkladığınız pikseli örnekler. 5× büyüteç aktif maske rengini gösterir. |
| **Koruma Fırçası** | `P` | Balık gözü, ince mercan uçları, kabarcık veya batık detaylarını yeşil boyayla temizleme dışında bırakır. |
| **Koruma Kementi (Çokgen / Serbest)** | `L` | Karmaşık özne sınırlarını tek hamlede korur: **Tıklayarak** çokgen noktaları bırakın (ilk noktaya yaklaşınca parlayan halka ile kapanır) veya **sürükleyerek** serbest kement çizin. `Enter` / çift tık kapatır, `Backspace` son noktayı geri alır, `Esc` iptal eder, `Boşluk` çizim sırasında kaydırır. |
| **Özneyi Koru (Yapay Zeka)** | `S` | Yerleşik U²-Net modeliyle hem ön plandaki hem arka plandaki özneler (ör. kaplumbağa ve dalgıç) üzerine pencereyi dondurmadan tek tıkla düzenlenebilir yeşil koruma maskesi oluşturur; tespit sırasında fotoğraf alanı grileştirilip canlı durum gösterilir. |
| **Koruma Maskesi Aç/Kapat & Ters Çevir** | `Shift + P` / `Shift + I` | **`Shift + P`** koruma maskesini silmeden geçici olarak devre dışı bırakıp tekrar açar (maske yoksa Özneyi Koru çalıştırır). **`Shift + I`** maskeyi ters çevirerek temizlenen suyu kilitler ve yalnızca özne üzerindeki lekeleri hedeflemenizi sağlar. |
| **Hazır Sahne Profilleri** | *Maske Ayarları* | **İnce Silt**, **Dengeli** (varsayılan) ve **Büyük Bokeh** düğmeleriyle sahneye uygun hassasiyet, hale payı ve boyut eşiklerini tek tıkla uygular. |
| **2. Tur Temizleme** | `2. Tur Temizle` (Alt Çubuk) | Temizlenmiş görüntüyü yeni bir tespit turuna aktarır; yeşil koruma maskesini ve gerçek orijinal fotoğrafı **Karşılaştır**, **Orijinali Geri Getir (`R`)** ve paylaşım için korur. |
| **Ekleme Fırçası** | `A` | Otomatik tespitin gözden kaçırdığı partikül veya lekeleri kırmızı maskeye elle ekler. |
| **Silgi** | `E` | **Koruma Fırçası (yeşil)**, **Ekleme Fırçası (kırmızı)**, **Koruma Kementi**, **Tek Tıkla Leke Kaldırma** ve **Özneyi Koru** düzenlemelerini siler. |
| **Tek Tıkla Leke Kaldır** | `Alt + Tık` (Maske) | Maske görünümünde (Damlalık dışındaki araçlarda) bir lekeye `Alt + Tık` yaparak lekenin tamamını yeşil iz bırakmadan doğrudan maskeden çıkarır (+1 px hale önleyici genişletmeyle). `Ctrl + Z` ile geri alınabilir, **Silgi (`E`)** ile yeniden maskelenebilir. |
| **Maske Renkleri** | `O` | *Maske Ayarları* panelinden veya `O` tuşuyla **Kırmızı**, **Camgöbeği (Cyan)**, **Neon Yeşil** ve **Siyah-Beyaz** görünümler arasında geçiş yapar. Turuncu/kırmızı mercanlar ve bulanık su için idealdir; tercihiniz kaydedilir ve 5× büyüteçte de uygulanır. |
| **Leke Bul (Kontrast Artırma)** | `V` | Temizleme sonrasında alt görünüm çubuğundan veya `V` ile açılan, **kaydedilen fotoğrafı etkilemeyen** yüksek kontrastlı önizleme (Lightroom *Visualize Spots* tarzı). Üst yüzen çubuktaki **`4×–32×`** kontrast şiddeti sürgüsüyle kalan nokta ve haleleri kolayca fark edin. Sonrası, Karşılaştır ve Yan Yana görünümlerinde çalışır. |
| **Leke Düzelt (Anında Onarım)** | `T` | Temizleme sonrası **Sonrası**, **Karşılaştır** veya **Yan Yana** (sağ panel) görünümünde kalan tekil lekelerin üzerinden geçin; fareyi bıraktığınız anda onarılır. **Sertlik** (`%0–100`, `Shift + [ / ]`) ile kenar yumuşaklığını ayarlayın. |
| **Orijinali Geri Getir** | `R` | Temizleme sonrası aşırı yumuşayan mercan, balık gözü veya dokulara orijinal pikselleri geri getirir. **Sertlik** (`%0–100`, `Shift + [ / ]`) iç kesikli çekirdek halkasıyla gösterilir; `%0` yumuşak geçiş, `%100` keskin kenar verir ve imleç halkasının dışına taşmaz. |
| **Karşılaştır / Yan Yana (2-Up)** | `M` / Görünüm Çubuğu | **Karşılaştır** sürgülü perdeyle, **Yan Yana (2-Up)** ise eşzamanlı kaydırma/yakınlaştırmalı iki panelle Öncesi/Sonrası gösterir. Yan Yana'da sağ panelde doğrudan `T` / `R` ile rötuş yaparken sol panelde ayna imleci görünür. |
| **Gezinme Haritası (Minimap)** | `%150+` yakınlaştırma | `%150` ve üzeri yakınlaştırmada sağ üstte otomatik görünür; mavi çerçeve görünür alanı gösterir, tıklayıp sürükleyerek fotoğraf üzerinde hızla gezinebilirsiniz. |
| **Son Açılan Fotoğraflar** | `Fotoğraf Aç ▾` | Yerel olarak açılan son 10 fotoğrafı küçük önizleme, boyut ve format bilgisiyle saklar; diskten silinen dosyaları otomatik temizler. |
| **Lightroom Geri Kaydetme** | `Ctrl + S` / `Ctrl + Shift + S` | Doğrudan bir fotoğrafla (ör. Birlikte Aç veya Lightroom *Edit In → Gırgır*) açıldığında alt çubukta **Orijinal dosyanın üzerine kaydet** kutusu görünür (`-Edit` dosyalarında otomatik açıktır). Geçici dosya ve `exiftool`/native TIFF XMP (`700`) + IPTC (`33723`) + EXIF korumasıyla güvenle üzerine yazar. |

### Kurulum ve Güncelleme (Windows)

Python, komut satırı veya ek araç kurmanıza gerek yoktur:

1. **[Releases (Sürümler)](../../releases/latest)** sayfasından **`Girgir-Setup.exe`** dosyasını indirin.
2. Kurulumu çalıştırıp **İleri → Kur** adımlarını tamamlayın. *(İmzasız açık kaynaklı uygulamalarda Windows ilk açılışta SmartScreen uyarısı gösterebilir; **"Ek bilgi → Yine de çalıştır"** seçeneğiyle devam edebilirsiniz.)*
3. **Gırgır**, masaüstünüzde ve Windows Başlat menüsünde normal bir masaüstü uygulaması olarak eklenir; tarayıcı sekmesi veya siyah komut penceresi olmadan kendi penceresinde açılır.
4. İlk açılışta sağ paneldeki **"LaMa Modelini İndir (~208 MB)"** düğmesine bir kez basın. Model bilgisayarınıza bir kez indirilir ve sonraki güncellemelerde korunur.

*(Kurulumsuz taşınabilir sürüm için Releases sayfasında **`Girgir-v<sürüm>-Windows-Portable.zip`** arşivi de sunulur.)*

**Güncelleme:** Yeni bir sürüm yayınlandığında Gırgır sağ panelde bildirim gösterir. **Şimdi Güncelle** düğmesine tıkladığınızda yeni sürüm uygulama içinde indirilir, doğrulanır, mevcut kurulumun üzerine sessizce güncellenir ve Gırgır otomatik yeniden başlatılır; indirdiğiniz yapay zeka modelleri ve ayarlarınız aynen korunur.

### Kurulum (macOS Apple Silicon — Beta)

> **Not:** macOS Apple Silicon (M1/M2/M3/M4, macOS 12+) sürümü şu anda **Beta** aşamasındadır ve Apple Developer ID ile **imzalanmamıştır**.

1. **[Releases (Sürümler)](../../releases/latest)** sayfasından **`Girgir-v<sürüm>-macOS-arm64-Beta.dmg`** dosyasını indirin.
2. İmajı açıp **`Girgir.app`** uygulamasını **`Applications`** klasörüne sürükleyin.
3. İlk açılışta Gatekeeper *"Apple doğrulayamıyor"* veya *"hasarlı"* uyarısı gösterirse Terminal'de bir kez şu komutu çalıştırın:
   ```bash
   xattr -cr /Applications/Girgir.app
   ```
   *(Alternatif: **Sistem Ayarları → Gizlilik ve Güvenlik → Yine de Aç**.)*
4. Uygulamayı açıp sağ paneldeki **"LaMa Modelini İndir (~208 MB)"** düğmesine bir kez basın. *(Uygulama içi tek tıkla güncelleme şimdilik Windows'a özeldir; macOS'ta bildirim Releases sayfasını açar.)*

### Kullanım

1. Sualtı fotoğrafınızı pencereye sürükleyip bırakın, **Fotoğraf Aç (`Ctrl + O`)** ile diskten seçin, **Fotoğraf Aç `▾`** menüsünden son açtığınız fotoğrafa dönün veya Windows'ta **Birlikte Aç → Gırgır** / Lightroom **Edit In** ile açın.
2. **Maskeyi hazırlayın:** İsterseniz üstteki **Sahne Profili** (**İnce Silt**, **Dengeli** veya **Büyük Bokeh**) düğmelerinden birini seçin, **Hassasiyet** ayarını düzenleyin ya da **Partikül Seç (`I`)** ile benzer lekeleri yakalayın (`Shift + Tık` hariç tut). Turuncu/kırmızı mercanlarda **`O`** ile maske rengini değiştirin; yanlış tekil bir lekeyi **`Alt + Tık`** ile anında maskeden çıkarın.
3. **Özneyi koruyun:** **Koruma Fırçası (`P`)**, **Koruma Kementi (`L`)** veya **Özneyi Koru (`S`)** ile hassas alanları koruma altına alın.
4. **Temizleyin, 2. tur ve ince rötuş:** **Temizle** düğmesine basın; **Karşılaştır** veya **Yan Yana (2-Up)** görünümünde inceleyin. İki aşamalı temizlik için **2. Tur Temizle** düğmesine basıp **`Shift + I`** (Ters Çevir) ile temiz suyu kilitleyip yalnızca özne üzerindeki lekeleri temizleyin (ya da **`Shift + P`** ile korumayı silmeden geçici kapatın). **Leke Bul (`V`)** ile gözden kaçan noktaları görün, **Leke Düzelt (`T`)** ve **Orijinali Geri Getir (`R`)** fırçalarıyla (`Shift + [ / ]` sertlik) son dokunuşları yapın.
5. **Kaydedin:** **`Ctrl + S`** veya **Kaydet** ile dışa aktarın (Lightroom `-Edit` dosyalarında kutu işaretliyken orijinal dosyanın üzerine güvenle kaydeder; **`Ctrl + Shift + S`** her zaman Farklı Kaydet açar).
6. *(İsteğe bağlı)* Açılış bildirim kartından, dışa aktarma sonrası pencereden veya üst çubuktaki **Fotoğraf Paylaş** bölümünden öncesi/sonrası fotoğraflarınızı paylaşarak ücretsiz yapay zeka modelinin eğitimine katkıda bulunabilirsiniz.

### Klavye Kısayolları

| Tuş | İşlev |
| :--- | :--- |
| `Ctrl + O` | Fotoğraf aç |
| `Ctrl + S` | Kaydet *(Lightroom üzerine kaydetme açıksa orijinalin üzerine yazar)* |
| `Ctrl + Shift + S` | Her zaman Farklı Kaydet aç |
| `Ctrl + 0` / `Ctrl + 1` *(veya `0` / `1`)* | Ekrana sığdır / %100 yakınlaştır |
| `I` | Partikül Seç (damlalık — benzer tüm lekeleri işaretle) |
| `Shift + Tık` (`I` aktifken) | Hariç Tutma Damlalığı (balık beneği, kum veya kabarcığı dışla) |
| `Alt + Tık` (`I` aktifken) | Tam tıklanan pikseli örnekle (en parlak noktaya kaymadan) |
| `P` | Koruma Fırçası (yeşil — batık, balık gözü ve mercanı koru) |
| `L` | Koruma Kementi (çokgen tıklama / serbest sürükleme; `Enter`/çift tık kapat, `Backspace` geri, `Esc` iptal) |
| `S` | Özneyi Koru (yerleşik U²-Net modeliyle otomatik yeşil koruma maskesi) |
| `Shift + P` | Koruma maskesini silmeden geçici olarak aç / kapat *(yoksa Özneyi Koru çalıştırır)* |
| `Shift + I` | Koruma maskesini ters çevir *(suyu kilitleyip yalnızca özneyi temizlemek için ideal)* |
| `A` | Ekleme Fırçası (kırmızı — gözden kaçan lekeleri ekle) |
| `E` | Silgi (elle ve otomatik eklenen maske ve koruma düzenlemelerini sil) |
| `Alt + Tık` (Maske görünümünde) | Tek tıkla lekeyi maskeden çıkar |
| `O` | Maske rengini değiştir (Kırmızı → Cyan → Neon Yeşil → Siyah-Beyaz) |
| `V` | Leke Bul (kaydedilen fotoğrafı etkilemeyen kontrast artırma önizlemesi) |
| `T` | Leke Düzelt (temizlenmiş fotoğrafta tekil lekeleri anında onar) |
| `R` | Orijinali Geri Getir (aşırı temizlenen alana orijinal pikselleri geri getir) |
| `M` | Maskeyi Düzenle / Karşılaştır geçişi |
| `Boşluk` / `H` | Görüntüyü kaydır |
| `[` / `]` · `Ctrl + Tekerlek` | Fırça boyutunu küçült / büyüt |
| `Shift + [` / `Shift + ]` | Fırça sertliğini / yumuşatmasını azalt / artır (`T` / `R`) |
| `Ctrl + Z` | Son işlemi / rötuşu geri al |
| `Ctrl + Y` / `Ctrl + Shift + Z` | Geri alınan işlemi / rötuşu yinele |
| `\` (basılı tut) | Orijinal fotoğrafa göz at |
| `?` | Uygulama içi Yardım penceresini aç |

### Yol Haritası

**Kısa Vade**
- **Makine Öğrenmesi Destekli Backscatter Tespit Modeli (`ONNX`):** Topluluk tarafından paylaşılan gerçek öncesi/sonrası sualtı fotoğraflarıyla hafif bir segmentasyon modeli eğiterek batık, mercan, kabarcık ve balık gözlerini partikülden çok daha az ayarla ayırmak.
- **Toplu İşlem (Batch) Kuyruğu:** Bir dalış günündeki birden fazla fotoğrafı sıraya ekleyip art arda temizleme ve dışa aktarma.
- **macOS Apple Silicon (`.dmg`) Sürümü (Beta):** `v0.5.1` ile imzasız **Beta** olarak eklendi; sonraki sürümlerde Apple Developer notarizasyonu ve tam macOS arayüz cilası planlanmaktadır.

**Orta ve Uzun Vade**
- **Adobe Lightroom Classic Eklentisi:** Sağ tıkla doğrudan *"Gırgır ile Düzenle"* entegrasyonu ve otomatik yığınlama.
- **CUDA / CoreML GPU Hızlandırma:** Linux ve macOS sistemlerde donanım hızlandırmalı çıkarım *(Windows DirectML GPU hızlandırması v0.4.0'da eklendi)*.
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

**Yeni Sürüm Yayınlama (Geliştirici):** `v` ile başlayan bir etiket (ör. `v0.5.1`) oluşturup GitHub'da yeni bir Release yayınladığınızda, GitHub Actions ([`.github/workflows/release.yml`](.github/workflows/release.yml)) tüm testleri çalıştırır; **`Girgir-Setup.exe`** (Inno Setup), **`Girgir-v<sürüm>-Windows-Portable.zip`** ve **`Girgir-v<sürüm>-macOS-arm64-Beta.dmg`** (Beta, imzasız) dosyalarını otomatik olarak derleyip Release sayfasına ekler.

### Lisans
- **Gırgır:** MIT Lisansı — © 2026 **Hakkı Alp Tekin** — ayrıntılar için [`LICENSE`](LICENSE).
- **Üçüncü Parti Modeller ve Kütüphaneler:** Uygulamayla gelen **`u2netp.onnx`** (U²-Net, Xuebin Qin vd. / `rembg` ONNX) ve isteğe bağlı **`lama_fp32.onnx`** (LaMa, Samsung AI Center / Carve ONNX) modelleri **Apache License 2.0** kapsamındadır. Tüm bildirimler ve lisans metni [`THIRD_PARTY_LICENSES.md`](THIRD_PARTY_LICENSES.md) dosyasındadır.

---

## English

A free, open-source **backscatter (suspended particulates and strobe reflections) cleaner** for underwater photographers that runs 100% locally on your computer.

The default interface language is **Turkish (`TR`)**; click **`TR | EN`** in the top-right corner at any time to switch to **English**.

### Features
- **Multi-Scale Backscatter Detection:** Combines a 3-scale shadow-lifted local median filter, conditional 2-pass dense-snow recovery, red-channel underwater SNR fusion, auto-calibrated strobe tint, ridge suppression, and rotation-invariant shape filtering to isolate fine silt through large soft bokeh while preserving wrecks, coral, and high-ISO grain.
- **Mask Overlay Colors (`O`):** Cycle between **Red**, **Cyan**, **Neon Green**, and **Pure B&W** mask views for instant contrast over warm corals and murky water — persisted in preferences and mirrored inside the 5× Eyedropper Loupe.
- **Multi-Subject Auto-Protect (`S`), Toggle (`Shift + P`), Invert (`Shift + I`), Lasso (`L`) & Click-to-Remove Blob (`Alt + Click`):** Protect both foreground and background subjects (e.g. a turtle and a diver) in one click asynchronously in the background without freezing the window (graying out the photo area with live status while running). Temporarily pause/resume protection without deleting your mask using **`Shift + P`**, or **`Shift + I`** to invert and clean specks on the subject only. Trace complex edges with **Lasso Protect (`L`)**, and **`Alt + Click`** any masked blob to remove the entire connected component cleanly without leftover green blotches.
- **1-Click Scene Presets & 2nd-Pass Iterative Cleaning:** Apply **Fine Silt**, **Balanced**, or **Large Bokeh** presets at the top of *Mask Controls* in one click. After cleaning, click **2nd Pass** to run a fresh detection pass on the cleaned result while preserving the true original for **Compare** and **Restore (`R`)**.
- **Pick Spot — Eyedropper (`I`) & Negative Exclusions (`Shift + Click`):** Click one backscatter speck to match all similar spots across the frame; `Shift + Click` fish spots, sand grains, or bubbles to exclude false positives, or `Alt + Click` to sample the exact pixel without snapping.
- **Speck Finder (`V`), 2-Up Side-by-Side View & High-Zoom Minimap:** Reveal missed specks and faint halos with the non-destructive **Speck Finder (`V`)** high-pass contrast boost (`4×–32×` gain slider), compare in **Split** or synchronized **2-Up Side-by-Side** view, and navigate smoothly with the top-right **Minimap** whenever zoomed in `>= 150%`.
- **Brush Hardness / Feather (`Shift + [ / ]`) for Post-Clean Retouching (`T` / `R`):** Fine-tune **Touch-Up (`T`)** and **Restore (`R`)** brushes with `0–100%` C¹ smoothstep hardness/feathering, inner core cursor ring, and live feathered preview — backed by `Ctrl + Z` / `Ctrl + Y` (`Ctrl + Shift + Z`) Undo/Redo across both mask and retouch workflows.
- **Hybrid Fast AI Healing (`lama_fp32.onnx` + Telea + DirectML GPU):** Uses tight-crop Telea with local ISO grain matching for small specks and smooth water, and native `512×512` LaMa AI inpainting for large soft bokeh and textured backgrounds. Automatically accelerates ONNX inference on Windows NVIDIA, AMD, and Intel GPUs via `onnxruntime-directml` with seamless CPU fallback; unmasked pixels remain bit-for-bit untouched.
- **True Lightroom "Edit In → Gırgır" Round-Trip & Recent Photos:** Large 16-bit TIFFs stream straight from disk and appear in the **Open Photo `▾` Recent Photos** dropdown (max 10 items with thumbnails). When launched with a file argument, the optional **Save back over original** checkbox (auto-enabled for `-Edit` filenames) lets **`Ctrl + S`** atomically overwrite the source file while preserving 16-bit depth, ICC profile, XMP (`700`), IPTC (`33723`), and EXIF metadata; **`Ctrl + Shift + S`** always opens Save As.
- **Native Desktop Integration & Broad Format Support:** Standalone `pywebview` window with native **Open / Save As** dialogs, **Open With → Gırgır**, and full support for 16-bit TIFF, PNG, JPEG (`jpg`/`jpeg`/`jpe`/`jfif`), WebP, AVIF, BMP, and JPEG 2000 (`jp2`/`j2k`).
- **Built-In Update Checker & Multi-Pass ML Training Support:** Shows a small, dismissible notification card on each launch inviting photographers to support the free next-gen AI backscatter detector. When multiple cleaning passes are run, the cumulative mask plus every pass's individual mask and intermediate result are buffered in memory and bundled together—cleared automatically when opening another photo or closing Gırgır. The donate dialog closes immediately on submit and blocks duplicate submissions of the same finished result. Shared copies are resized to at most 2400 px with GPS and technical camera metadata stripped locally — anonymous or credited on the **Thanks** tab.

### Complete Tools Reference

| Tool / Feature | Shortcut | Description |
| :--- | :--- | :--- |
| **Pan** | `H` / `Space` | Drag freely around zoomed images. Holding `Space` temporarily switches to Pan inside any tool, including mid-polygon Lasso drawing. |
| **Pick Spot (Eyedropper)** | `I` | Click a backscatter speck to match all similar spots by luminance jump, strobe tint, background brightness, and size. **`Shift + Click`** adds negative exclusions (fish spots, sand, bubbles); **`Alt + Click`** samples the exact pixel without snapping. The 5× loupe mirrors the active mask color. |
| **Protect Brush** | `P` | Paint green over fish eyes, delicate coral tips, bubbles, or wreck details to keep them strictly untouched. |
| **Lasso Protect (Polygon / Freehand)** | `L` | Trace complex subjects in one pass: **click** to drop polygon vertices (glowing snap ring closes on the first vertex) or **drag** to draw freehand. `Enter` / double-click commits, `Backspace` removes the last vertex, `Esc` cancels, and `Space` pans mid-polygon. |
| **Auto-Protect Subject (AI)** | `S` | Generates an editable green Protect mask over both foreground and background subjects (e.g. a turtle and a diver) asynchronously in the background without freezing the window; grays out the photo area with live status while running. |
| **Protect Mask Toggle & Invert** | `Shift + P` / `Shift + I` | **`Shift + P`** pauses or resumes the protect mask without deleting it (runs Auto-Protect if none exists). **`Shift + I`** inverts the mask to lock clean water and target specks on the subject only. |
| **Scene Presets** | *Mask Controls* | 1-click **Fine Silt**, **Balanced** (default), and **Large Bokeh** presets that dial in sensitivity, halo margin, and size thresholds for the scene. |
| **2nd-Pass Cleaning** | `2nd Pass` (Footer) | Promotes the Pass-1 cleaned result as the input for a fresh detection pass while keeping your green protect mask and the true original intact for **Compare**, **Restore (`R`)**, and donations. |
| **Add Brush** | `A` | Paint red over missed backscatter specks or blobs to include them in healing. |
| **Eraser** | `E` | Erase strokes across Protect (green), Add (red), Lasso, Click-to-Remove exclusions, and Auto-Protect masks. |
| **Click-to-Remove Blob** | `Alt + Click` (Mask) | In Mask view (any tool except Eyedropper), `Alt + Click` a masked speck or blob to remove the entire connected component cleanly into a hidden exclusion layer (+1 px anti-fringe dilation, zero leftover green blotches). Undoable via `Ctrl + Z` and erasable via **Eraser (`E`)**. |
| **Mask Overlay Colors** | `O` | Switch between **Red**, **Cyan**, **Neon Green**, and **Pure B&W** mask views from *Mask Controls* or by pressing `O`. Remembered across launches and mirrored inside the 5× Eyedropper Loupe. |
| **Speck Finder (Contrast Boost)** | `V` | Non-destructive Lightroom *Visualize Spots*-style high-pass contrast view on After, Compare, and 2-Up views with a live **`4×–32×`** gain slider in the floating context pill. Never alters exported images. |
| **Touch-Up (Spot Heal)** | `T` | Paint directly over leftover specks in After, Compare, or 2-Up (right pane) view to heal them immediately on release. Adjust **Hardness** (`0–100%`, `Shift + [ / ]`) to control edge feathering. |
| **Restore Original** | `R` | Paint original unhealed pixels back onto over-healed coral, eyes, or textures. **Hardness** (`0–100%`, `Shift + [ / ]`) shows an inner dashed core ring — `0%` feathers smoothly across the full radius, `100%` gives a crisp 1-px edge with zero bleed outside the cursor. |
| **Compare / 2-Up Side-by-Side** | `M` / View Dock | Switch between draggable **Compare** curtain and synchronized **2-Up Side-by-Side** view. In 2-Up, retouch directly on the right (After) pane with a synchronized mirror cursor on the left (Before) pane. |
| **Minimap Navigator** | `>= 150%` zoom | Floating top-right glass navigator showing the photo thumbnail and `#4fb3ff` viewport rectangle. Click or drag inside the minimap to pan quickly at high zoom. |
| **Recent Photos Dropdown** | `Open Photo ▾` | Persistent list of the last 10 locally opened photos with embedded thumbnails, dimensions, and format (auto-pruning deleted files). |
| **Lightroom Save Back** | `Ctrl + S` / `Ctrl + Shift + S` | When launched with a file argument (e.g. Lightroom *Edit In → Gırgır*), shows an optional **Save back over original** checkbox (auto-checked for `-Edit` filenames). Writes atomically via temp file while preserving 16-bit depth, ICC profile, XMP (`700`), IPTC (`33723`), and EXIF tags. |

### Installation & Updates (Windows)

No Python, command line, or extra tools required:

1. Download **`Girgir-Setup.exe`** from the **[Releases](../../releases/latest)** page.
2. Run the installer and follow **Next → Install**. *(On first launch, Windows SmartScreen may show a warning for unsigned open-source apps; click **"More info → Run anyway"** to proceed.)*
3. **Gırgır** installs as a regular desktop application on your Desktop and Start Menu, opening in its own standalone window with no browser tabs or terminal window.
4. On first launch, click **"Download LaMa Model (~208 MB)"** once in the right panel. The model is saved locally and preserved across future updates.

*(A no-install portable archive, **`Girgir-v<ver>-Windows-Portable.zip`**, is also available on the Releases page.)*

**Updates:** When a new release is published, Gırgır displays a banner in the right panel. Click **Update Now** to download, verify, silently install in place, and automatically relaunch Gırgır — your downloaded AI models and settings stay intact.

### Installation (macOS Apple Silicon — Beta)

> **Note:** The macOS Apple Silicon (M1/M2/M3/M4, macOS 12+) build is currently in **Beta** and **unsigned** (no Apple Developer ID notarization yet).

1. Download **`Girgir-v<ver>-macOS-arm64-Beta.dmg`** from the **[Releases](../../releases/latest)** page.
2. Open the DMG and drag **`Girgir.app`** into **`Applications`**.
3. If macOS Gatekeeper blocks first launch (*"Apple cannot verify..."* or *"is damaged"*), run once in Terminal:
   ```bash
   xattr -cr /Applications/Girgir.app
   ```
   *(Alternative: **System Settings → Privacy & Security → Open Anyway**.)*
4. Launch Gırgır and click **"Download LaMa Model (~208 MB)"** once in the right panel. *(1-click in-app self-update is Windows-only for now; macOS opens the Releases page to grab the latest `.dmg`.)*

### How to Use

1. Drag and drop your underwater photo into the window, click **Open Photo (`Ctrl + O`)** to load straight from disk, pick from **Open Photo `▾` Recent Photos**, or launch via **Open With → Gırgır** / Lightroom **Edit In**.
2. **Build the mask:** Pick a **Scene Preset** (**Fine Silt**, **Balanced**, or **Large Bokeh**), tune **Sensitivity**, or use **Pick Spot (`I`)** to match similar specks (`Shift + Click` to exclude). Press **`O`** to switch mask overlay color on warm corals, or **`Alt + Click`** any unwanted blob to drop it cleanly.
3. **Protect your subject:** Run **Auto-Protect (`S`)**, trace complex edges with **Lasso Protect (`L`)**, or brush with **Protect (`P`)**.
4. **Clean, 2nd pass & refine:** Click **Clean Backscatter** and inspect in **Compare** or **2-Up Side-by-Side** view. For two-stage cleaning, click **2nd Pass** and press **`Shift + I`** (Invert) to lock the clean water and clean only the subject (or **`Shift + P`** to pause protection without deleting the mask). Toggle **Speck Finder (`V`)** to spot missed specks, and refine with **Touch-Up (`T`)** or **Restore (`R`)** (`Shift + [ / ]` hardness).
5. **Save:** Press **`Ctrl + S`** or click **Save** (atomically saves back over Lightroom `-Edit` files when checked; **`Ctrl + Shift + S`** always opens Save As).
6. *(Optional)* Use the startup support notification card, post-export dialog, or **Share Photos** in the top bar to share resized training pairs — anonymous or credited on the **Thanks** tab.

### Keyboard Shortcuts

| Key | Action |
| :--- | :--- |
| `Ctrl + O` | Open photo |
| `Ctrl + S` | Save *(saves back in-place when Lightroom Save Back is checked)* |
| `Ctrl + Shift + S` | Always open Save As |
| `Ctrl + 0` / `Ctrl + 1` *(or `0` / `1`)* | Fit to screen / 100% zoom |
| `S` | Auto-Protect Subject (automatic green protect mask via bundled U²-Net) |
| `Shift + P` | Toggle protect mask on / off without deleting *(runs Auto-Protect if none exists)* |
| `Shift + I` | Invert protect mask *(lock the water and clean only the subject — ideal for a 2nd pass)* |
| `I` | Pick Spot (eyedropper — highlight all matching spots) |
| `Shift + Click` (with `I`) | Negative Eyedropper (exclude fish spots, sand, or bubbles) |
| `Alt + Click` (with `I`) | Exact pixel sample (disable peak snapping) |
| `Alt + Click` (in Mask view) | Remove entire connected mask blob |
| `P` | Protect Brush (green — keep wrecks, fish eyes, and coral) |
| `L` | Lasso Protect (polygon click / freehand drag; `Enter`/double-click close, `Backspace` undo vertex, `Esc` cancel) |
| `O` | Cycle mask overlay color (Red → Cyan → Neon Green → Pure B&W) |
| `V` | Toggle Speck Finder (non-destructive contrast boost) |
| `A` | Add Brush (red — mark missed specks) |
| `E` | Eraser (remove manual, Lasso, Alt+Click, or Auto-Protect mask edits) |
| `T` | Touch-Up Brush (instant spot heal leftover specks on result) |
| `R` | Restore Brush (paint original pixels back onto over-healed areas) |
| `M` | Toggle Edit Mask / Compare view |
| `Space` / `H` | Pan canvas |
| `[` / `]` · `Ctrl + Scroll` | Decrease / increase brush size |
| `Shift + [` / `Shift + ]` | Decrease / increase brush hardness / feather (`T` / `R`) |
| `Ctrl + Z` | Undo last stroke / retouch |
| `Ctrl + Y` / `Ctrl + Shift + Z` | Redo last undone stroke / retouch |
| `\` (hold) | Peek at original photo |
| `?` | Open in-app Help & User Guide |

### Roadmap

**Near-Term**
- **ML-Assisted Backscatter Detector (`ONNX`):** Train a lightweight segmentation model on community-contributed real underwater before/after pairs to separate backscatter from wrecks, coral, bubbles, and fish eyes with far less manual tweaking.
- **Batch Processing Queue:** Queue multiple photos from a dive trip for sequential cleaning and export.
- **macOS Apple Silicon (`.dmg`) Build (Beta):** Shipped as an unsigned **Beta** in `v0.5.1`; Apple Developer notarization and full macOS polish planned for a future release.

**Mid & Long-Term**
- **Adobe Lightroom Classic Plugin:** Direct right-click *"Edit in Gırgır"* integration with automatic stacking.
- **CUDA / CoreML GPU Acceleration:** Hardware-accelerated inference on Linux and macOS *(Windows DirectML GPU acceleration shipped in v0.4.0)*.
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

**Publishing a New Release (Maintainer):** Push a tag starting with `v` (e.g., `v0.5.4`) or publish a Release on GitHub. GitHub Actions ([`.github/workflows/release.yml`](.github/workflows/release.yml)) automatically runs all tests, builds **`Girgir-Setup.exe`** (Inno Setup), **`Girgir-v<ver>-Windows-Portable.zip`**, and **`Girgir-v<ver>-macOS-arm64-Beta.dmg`** (Beta, unsigned) with your repo metadata baked in, and attaches them to the Release page.

### License
- **Gırgır:** MIT License — © 2026 **Hakkı Alp Tekin** — see [`LICENSE`](LICENSE).
- **Third-Party Models & Libraries:** Bundled **`u2netp.onnx`** (U²-Net, Xuebin Qin et al. / `rembg` ONNX) and optional **`lama_fp32.onnx`** (LaMa, Samsung AI Center / Carve ONNX) are licensed under **Apache License 2.0**. Full notices and license text are in [`THIRD_PARTY_LICENSES.md`](THIRD_PARTY_LICENSES.md).
