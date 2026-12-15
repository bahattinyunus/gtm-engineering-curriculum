# 4.2. Şablonların Ölümü ve Bağlamsal Mesaj Sentezi

> *"Kişiselleştirme, bir e-postanın ilk cümlesine 'LinkedIn profilinizi gördüm, harika işler yapıyorsunuz' yazmak değildir. Gerçek bağlamsal sentez, alıcının şu an yaşadığı operasyonel acı ile ürününüzün mimari çözümü arasında inkâr edilemez bir nedensellik bağı kurmaktır."*

---

## 1. Statik Şablonların Neden Çöktüğü

İkinci nesil satış otomasyonunun omurgası olan `Merhaba {{FirstName}}, {{CompanyName}} şirketindeki {{Title}} rolünüzü gördüm` biçimindeki statik şablonlar, iki yapısal nedenle artık işlevsizdir:

1. **Örüntü Körlüğü (Pattern Blindness):** Karar vericiler (VP Engineering, CISO, Head of Data) haftada onlarca benzer değişken-ikame (Mad-Libs) e-postası alır. İnsan beyni ilk 1.5 saniyede şablon yapısını tanır ve mesajı okumadan arşivler.
2. **İstatistiksel Spam Parmak İzi:** E-posta servis sağlayıcıları (Google Workspace, Microsoft 365) metin gövdelerini yalnızca anahtar kelimelerle değil, **shingling / MinHash ve gömme (embedding) kümelemesi** ile analiz eder. Yüzlerce alıcıya yalnızca 3 değişkeni değişen aynı iskeleti göndermek, gönderici alan adını hızla spam klasörüne düşürür.

**Bağlamsal Mesaj Sentezi (Contextual Message Synthesis)**, değişken doldurmak yerine; Modül 4.1'de üretilen `AccountDossier` bulgularını, alıcının rol sorumluluklarını (Persona) ve ürünümüzün teknik değer önerilerini bir **Zincirleme Düşünce (Chain-of-Thought — CoT)** akıl yürütme boru hattında sentezler.

---

## 2. Sinyalden Değer Önerisine Köprü Kurma (Signal-to-Value-Prop Bridge)

İyi bir B2B teknik mesajı, dört ardışık mantıksal halkadan oluşur:

```text
[1. GÖZLEM / SİNYAL]         "Son 30 günde 4 Senior Data Engineer ilanı açtınız;
 (Doğrulanmış Gerçek)         tüm ilanlarda dbt + Snowflake maliyet optimizasyonu geçiyor."
          │
          ▼
[2. ÇIKARIM / DARBOĞAZ]      "Veri ekibiniz hızlı büyürken sorgu maliyetleri ve
 (Operasyonel Hipotez)        model bağımlılıkları darboğaz üretiyor olmalı."
          │
          ▼
[3. MEKANİZMA / KANIT]       "Bizim motorumuz Snowflake sorgu planlarını AST seviyesinde
 (Ürünün Somut Etkisi)        analiz edip benzer ölçekteki ekiplerde faturayı %34 düşürüyor."
          │
          ▼
[4. DÜŞÜK SÜRTÜNMELİ CTA]    "Mevcut dbt DAG yapınızda ne kadar tasarruf potansiyeli
 (İlgi Odaklı Kapanış)        olduğunu gösteren 3 dakikalık teknik özeti paylaşayım mı?"
```

### Anti-Desenler (Kaçınılması Gerekenler)
* **Sahte İltifat (Flattery):** *"Harika büyümenizi tebrik ederim!"* — Bilgi değeri sıfırdır, satıcı sinyali verir.
* **Özellik Dökümü (Feature Dump):** Ürün broşüründeki 6 özelliği tek paragrafa yığmak.
* **Erken Takvim Dayatması:** *"Salı 14:00'te 30 dakikalık demo yapalım mı?"* yerine düşük sürtünmeli, değer odaklı (interest-based) bir çağrı kullanmak.

---

## 3. Yapılandırılmış Prompt Mimarisi (Structured Prompt Architecture)

Üretim ortamında "tek bir uzun paragraf prompt" yazmak bakım ve test edilebilirliği öldürür. Bunun yerine **4 katmanlı modüler XML/Markdown bölümlü prompt mimarisi** kullanılır:

1. **Sistem Kimliği & Negatif Kısıtlar (`<system_constraints>`):** Yasak kelimeler, maksimum kelime sayısı, ton sınırları.
2. **Ürün Değer Matrisi (`<value_proposition_matrix>`):** Sinyal tipine göre hangi teknik mekanizmanın ve vaka çalışmasının eşleşeceği.
3. **Kalibre Edilmiş Az-Örnekli Gösterimler (`<few_shot_examples>`):** Yalnızca iyi örnekler değil, *neden reddedildiği açıklanan kötü örnekler* (contrastive few-shot).
4. **Çalışma Zamanı Bağlamı (`<account_context>`):** `AccountDossier` JSON'u, alıcı personası ve seçilen tekil birincil sinyal.

---

## 4. Pydantic Çıktı Şeması ve CoT Ayrıştırması

Modelin önce düşünmesini (Chain-of-Thought), ardından nihai metni üretmesini **yapılandırılmış JSON çıktı (Structured Outputs)** ile zorunlu kılarız. Kritik mühendislik detayı: `reasoning_trace` alanı yalnızca loglama, hata ayıklama ve `LLM-as-a-Judge` denetimi içindir; dış dünyaya gönderilen e-posta yalnızca `subject_line` ve `email_body` alanlarını kullanır.

```python
from __future__ import annotations
from typing import Literal
from pydantic import BaseModel, Field, field_validator

BANNED_CLICHES = [
    "umarım bu e-posta size iyi ulaşır",
    "hope this email finds you well",
    "devrim niteliğinde",
    "oyun değiştirici",
    "game-changer",
    "hızlı bir 15 dakikalık görüşme",
    "synergy",
]

class SignalToValueBridge(BaseModel):
    selected_signal_quote: str = Field(
        description="AccountDossier içinden seçilen tekil ve en güçlü gözlem."
    )
    inferred_operational_pain: str = Field(
        description="Bu sinyalin hedef personada yarattığı somut teknik/iş darboğazı."
    )
    product_mechanism: str = Field(
        description="Ürünün bu darboğazı nasıl çözdüğünü açıklayan tek cümlelik mekanizma."
    )
    proof_point: str = Field(
        description="Benzer segmentten somut metrik veya teknik referans."
    )

class SynthesizedMessage(BaseModel):
    # 1. Aşama: Görünmez Akıl Yürütme (Chain-of-Thought)
    bridge: SignalToValueBridge
    persona_tone_check: Literal["executive_concise", "technical_peer", "ops_pragmatic"]
    
    # 2. Aşama: Gönderime Hazır Çıktı
    subject_line: str = Field(
        min_length=6,
        max_length=55,
        description="Küçük/doğal harfli, tıklama tuzağı olmayan 2-5 kelimelik konu satırı."
    )
    email_body: str = Field(
        description="Düz metin (HTML yok), 65-115 kelime arası, en fazla 3 kısa paragraf."
    )
    call_to_action_type: Literal["asset_offer", "diagnostic_question", "peer_benchmark"]
    referenced_source_url: str = Field(
        description="Mesajdaki gözlemin dayandığı doğrulanmış kaynak URL."
    )

    @field_validator("email_body")
    @classmethod
    def enforce_word_count_and_no_cliches(cls, v: str) -> str:
        words = v.split()
        if not (50 <= len(words) <= 130):
            raise ValueError(f"Kelime sayısı sınır dışı: {len(words)} (hedef: 50-130).")
        lowered = v.lower()
        for phrase in BANNED_CLICHES:
            if phrase in lowered:
                raise ValueError(f"Yasaklı şablon ifadesi tespit edildi: '{phrase}'")
        if v.count("!") > 0:
            raise ValueError("Ünlem işareti (!) B2B teknik ton kısıtına aykırıdır.")
        return v
```

---

## 5. Persona ve Ton Kalibrasyonu

Aynı şirket sinyali, farklı karar vericilere tamamen farklı bir dil ve soyutlama düzeyiyle aktarılmalıdır. Bir **VP of Engineering** mimari gecikme (latency) ve mühendislik zamanı ile ilgilenirken, bir **CFO** nakit akışı ve birim ekonomi (unit economics) ile ilgilenir:

| Hedef Persona | Odak Metrikleri | Dil ve Üslup Kısıtı | Örnek Açılış Çerçevesi |
| :--- | :--- | :--- | :--- |
| **CTO / VP Engineering** | Mühendislik hızı, teknik borç, güvenilirlik (SLA), gecikme | Meslektaş tonu (`technical_peer`), jargon doğru ve ölçülü, sıfır pazarlama süsü | *"Postgres'ten ClickHouse'a geçiş yazınızda ETL bakım yükünden bahsetmişsiniz..."* |
| **VP Sales / CRO** | Pipeline hızı, dönüşüm oranı, CAC payback, kota tutturma | Kısa, sonuç odaklı (`executive_concise`), gelir/zaman etkisi ilk 2 cümlede | *"EMEA ekibini 12 yeni AE ile büyütürken hesap araştırması SDR kapasitesini sıkıştırıyor olmalı..."* |
| **RevOps / GTM Engineer** | Veri hijyeni, API maliyeti, idempotency, CRM senkronizasyonu | Pragmatik (`ops_pragmatic`), mimari ve şema odaklı | *"Tekil zenginleştirme sağlayıcısında catch-all oranı yüksekken CRM'de tekilleştirme..."* |
| **CISO / Security Lead** | Uyumluluk (`SOC2`, `ISO 27001`), saldırı yüzeyi, denetim süresi | Temkinli, kanıt odaklı, sıfır abartı | *"Kurumsal segment açılımıyla birlikte SOC2 Type II denetim hazırlığı ilanlarınızda öne çıkıyor..."* |

---

## 6. Few-Shot Kalibrasyon ve Karşıt Örneklem (Contrastive Few-Shot)

LLM'ler yalnızca "iyi örnek" gördüğünde ortalama bir pazarlama diline kayma eğilimindedir. Sistem promptuna **Altın Örnekler (Golden Examples)** ile birlikte **Reddedilmiş Örnekler (Negative Examples)** eklemek, çıktı varyansını dramatik biçimde azaltır:

```xml
<few_shot_calibration>
  <example type="REJECTED" reason="Sahte iltifat, ünlem kullanımı, sinyal-ürün kopukluğu">
    <subject>Harika büyümeniz hakkında!</subject>
    <body>Merhaba Ahmet Bey, Acme'nin son yatırım turunu tebrik ederim! Gerçekten harika işler yapıyorsunuz. Bizim yapay zeka destekli devrim niteliğindeki platformumuz satışlarınızı 10x artırabilir. Yarın 15 dakika görüşelim mi?</body>
  </example>

  <example type="GOLDEN" persona="technical_peer" signal="JOB_POST">
    <subject>dbt + Snowflake maliyetleri</subject>
    <body>Ahmet Bey,

Son iki haftada açtığınız Senior Data Engineer ilanlarında dbt modellerinin Snowflake maliyetlerini optimize etme maddesi özellikle dikkat çekiyor.

Model sayısı 400'ü geçtiğinde gereksiz tam yenilemeler (full refresh) genelde veri ambarı faturasının %30'undan fazlasını oluşturuyor. Geliştirdiğimiz statik DAG analizörü, sorgu geçmişini okuyup hangi modellerin artımlı (incremental) yapıya geçmesi gerektiğini otomatik çıkarıyor.

Benzer ölçekte bir fintech ekibinin 3 haftada nasıl %34 tasarruf ettiğini özetleyen teknik notu paylaşmamı ister misiniz?</body>
  </example>
</few_shot_calibration>
```

---

## 7. Sıcaklık (Temperature) ve Çeşitlilik Kontrolü

Aynı kampanya içinde farklı alıcılara giden mesajların birbirine benzememesi (anti-fingerprinting), ancak halüsinasyon da üretmemesi için parametre kalibrasyonu kritik önemdedir:

* **Sentez Aşaması (`temperature = 0.35`, `top_p = 0.9`):** Yapısal çeşitliliği korurken olgusal sadakati bozmaz.
* **Konu Satırı Varyasyonu:** Sabit 1 konu satırı kalıbı yerine 4 farklı yapısal arketip (örn. *teknik terim*, *soru*, *kaynak referansı*, *kısa gözlem*) arasından deterministik hash ile seçim yapılır.
* **Metin Benzerlik Kapısı (Similarity Gate):** Üretilen yeni mesaj, son 24 saatte aynı alan adından gönderilen mesajlarla kosinüs benzerliği açısından karşılaştırılır. Benzerlik `> 0.82` ise mesaj yeniden yazdırılır.

---

## 8. Mühendislik Kontrol Listesi

- [ ] **Tek Sinyal Odaklılığı:** Her mesajda `AccountDossier` içindeki tüm bulgular yığılmıyor; yalnızca en yüksek ağırlıklı 1–2 sinyal seçiliyor.
- [ ] **CoT Ayrıştırması:** `bridge` (akıl yürütme) alanları şema içinde zorunlu kılındı, ancak son kullanıcıya gönderilen gövdeye sızdırılmıyor.
- [ ] **Deterministik Kısıt Doğrulayıcıları:** Kelime sayısı, ünlem yasağı, yasaklı klişe listesi ve konu satırı uzunluğu Pydantic validator katmanında uygulanıyor.
- [ ] **Persona Bazlı Sistem Promptları:** Teknik, yönetici ve operasyonel roller için ayrı ton profilleri tanımlandı.
- [ ] **Contrastive Few-Shot:** Prompt şablonunda en az 2 altın (golden) ve 2 reddedilmiş (rejected) örnek bulunuyor.
- [ ] **Benzerlik Koruması:** Gönderim öncesi aynı kampanyadaki mesajlar arasında yüksek yapısal benzerlik (`> 0.82`) kontrol ediliyor.
- [ ] **Versiyonlama:** Prompt şablonları kod tabanında versiyonlanıyor (`prompt_version = "v2.4.1"`) ve her gönderilen mesajın CRM kaydına bu versiyon kimliği işleniyor (A/B analizi için).
