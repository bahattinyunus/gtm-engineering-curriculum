> *“İnsan bu dünyaya ilim ve dua vasıtasıyla tekemmül etmek için gelmiştir.”*  
> — **Bediüzzaman Said Nursî**

﻿# gtm-engineering-curriculum: Otonom Gelir Mimarisi ve Pazara Giriş Mühendisliği

> *"Yazılım dünyayı yiyor; ancak yapay zeka ve otonom veri boru hatları, yazılımın pazara sunulma biçimini yeniden inşa ediyor."*  
> — **Marc Andreessen** (Uyarlama: Modern GTM Mimarisi Manifestosu)

> *"Bir süreci otomatikleştirmeden önce onu ilk prensiplerine kadar soyun. Verimsiz bir satış hunisini otomatikleştirmek, yalnızca daha hızlı hata üretmenizi sağlar."*  
> — **Bill Gates** (Operasyonel Otomasyon İlkesi)

---

## Manifesto ve Mühendislik Paradigması

Geleneksel B2B büyüme (growth) ve satış modelleri, doğrusal bir insan gücü denklemine dayanır: **Daha fazla gelir = Daha fazla satış temsilcisi (SDR/AE) + Daha fazla manuel e-posta**. Ancak modern yazılım ekosisteminde bu denklem, azalan marjinal getiri yasası (Law of Diminishing Returns) nedeniyle çökmüştür.

**Go-to-Market (GTM) Engineering**, pazarlama ve satış operasyonlarını bir "ikna ve el yordamı" zanaatından çıkarıp; **dağıtık veri boru hatları (data pipelines), olasılıksal yapay zeka ajanları, kimlik çözümleme (entity resolution) algoritmaları ve olay güdümlü (event-driven) sistem mimarisi** temelinde çalışan deterministik bir mühendislik disiplinine dönüştürür.

Bu depo; hazır SaaS araçlarının arayüzlerine tıklamayı öğreten bir kullanım kılavuzu değil, bir şirketin tüm gelir motorunu sıfırdan kodlayabilen, ölçekleyebilen ve otonom hale getirebilen **GTM Mühendisleri** yetiştirmek için tasarlanmış açık kaynaklı bir başucu müfredatıdır.

---

## Temel Mühendislik İlkeleri (First Principles)

> *"İlk prensiplerden düşünmek, bir problemi en temel gerçeklerine kadar parçalayıp akıl yürütmeyi oradan inşa etmektir; başkalarının ne yaptığını kopyalamak (analojiyle düşünmek) değil."*  
> — **Aristoteles / Elon Musk**

Bu müfredattaki her mimari karar, aşağıdaki 6 temel mühendislik aksiyomuna dayanır:

1. **Araç Agnostik Sistem Tasarımı (Tool-Agnostic Architecture):** Clay, n8n, Apollo veya Salesforce yalnızca birer soyutlama katmanıdır (abstraction layer). Bir GTM mühendisi bu araçlara bağımlı kalmaz; alttaki HTTP/REST protokollerini, Webhook olay döngülerini, kuyruk (queue) mimarilerini ve ilişkisel/vektörel veri şemalarını yönetir.
2. **Sinyal Odaklı Yürütme (Signal-Driven Execution):** Statik listelere "soğuk" (cold) mesaj göndermek yerine; hedef kurumların dijital ayak izlerinden (yatırım turları, DNS/SSL değişiklikleri, iş ilanı anahtar kelimeleri, GitHub commit aktiviteleri, SEC/Resmi Gazete bildirimleri) satın alma niyetini (**Intent**) matematiksel olarak çıkarmak esastır.
3. **Şelale Zenginleştirme (Waterfall Enrichment):** Hiçbir tekil veri sağlayıcısı (Data Provider) %100 kapsama ve doğruluğa sahip değildir. Maliyet, gecikme (latency) ve doğruluk optimizasyonu yaparak birden fazla API kaynağını sırayla sorgulayan yedekli veri boru hatları inşa edilir.
4. **Deterministik Koruma Bariyerleri (Deterministic Guardrails):** Büyük Dil Modellerinin (LLM) olasılıksal doğasından kaynaklanan halüsinasyonları ve CRM veri kirliliğini önlemek için; tüm ajan çıktıları katı şema doğrulamalarından (`Pydantic` / `JSON Schema`) ve kural tabanlı filtrelerden geçirilmeden dış dünyaya açılmaz.
5. **Eşgüçlülük ve Durum Yönetimi (Idempotency & Statefulness):** Dağıtık sistemlerde ağ hataları veya tekrarlanan webhook tetiklemeleri nedeniyle aynı karar vericiye iki kez mesaj atılmasını önlemek için her işlem idempotent anahtarlarla (`idempotency_key`) mühürlenir.
6. **Geri Besleme Döngüsü (Closed-Loop Telemetry):** Gelir sistemi açık uçlu bir boru değil, kapalı bir kontrol döngüsüdür (Control Loop). CRM'den dönen toplantı, fırsat ve satış sonuçları; sinyal ağırlıklarını ve ajan promptlarını otomatik olarak kalibre eder.

---

## Sistem Mimarisi: Otonom Gelir Motoru Topolojisi

Modern bir GTM mühendislik altyapısı, birbirine gevşek bağlı (loosely coupled) dört ana katmandan oluşur:

```text
[1. SİNYAL KATMANI]          [2. VERİ & KİMLİK KATMANI]       [3. AJAN & KARAR KATMANI]       [4. İLETİM & KAYIT KATMANI]
  • Web Scrapers (Playwright)  • Entity Resolution Engine      • Deep Research RAG Agents       • Multi-Domain SMTP Cluster
  • Job Boards & RSS/Atom      • Waterfall API Orchestrator    • Dynamic ICP Lead Scorer        • Stateful Sequence Engine
  • Tech Stack / DNS Watchers  • SMTP & Domain Verifiers       • Hyper-Personalization LLM      • Bi-Directional CRM Sync
  • Product Telemetry (PLG)    • Feature Store (Postgres/DuckDB)• LLM-as-a-Judge Guardrail       • Revenue Attribution DB
               │                             │                                │                                │
               └──────────► [Event Bus / Redis Streams / Kafka] ◄─────────────┴────────────────────────────────┘
```

---

## Depo Dizin Yapısı (Repository Architecture)

```text
gtm-engineering-curriculum/
├── README.md
├── docs/
│   ├── 01-ilk-prensipler-ve-gelir-mimarisi/
│   │   ├── 01-icp-ve-tam-veri-modelleme.md
│   │   ├── 02-olay-gudumlu-gelir-donguleri.md
│   │   └── 03-gtm-veri-ambari-semasi.md
│   ├── 02-sinyal-muhendisligi-ve-veri-toplama/
│   │   ├── 01-aktif-ve-pasif-sinyal-taksonomisi.md
│   │   ├── 02-dayanikli-web-kazima-ve-anti-bot.md
│   │   └── 03-change-data-capture-ve-izleme.md
│   ├── 03-veri-zenginlestirme-ve-kimlik-cozumleme/
│   │   ├── 01-entity-resolution-ve-golden-record.md
│   │   ├── 02-waterfall-enrichment-algoritmalari.md
│   │   └── 03-veri-hijyeni-ve-smtp-dogrulama.md
│   ├── 04-otonom-ajan-orkestrasyonu/
│   │   ├── 01-derin-arastirma-ajanlari-rag.md
│   │   ├── 02-baglamsal-mesaj-sentezi.md
│   │   └── 03-llm-as-a-judge-ve-guardrails.md
│   ├── 05-teslimat-altyapisi-ve-itibar-yonetimi/
│   │   ├── 01-kriptografik-eposta-kimlik-dogrulama.md
│   │   ├── 02-ikincil-alan-adi-izolasyonu-ve-warmup.md
│   │   └── 03-cok-kanalli-durum-makineleri.md
│   └── 06-gelir-analitigi-ve-atis-kontrolu/
│       ├── 01-cok-temasli-atribusyon-modelleri.md
│       └── 02-kapali-devre-lead-scoring-optimizasyonu.md
├── labs/
│   ├── 01-intent-signal-scraper/          # Playwright + Redis Streams ile sinyal yakalayıcı
│   ├── 02-waterfall-enrichment-engine/    # Asyncio + httpx ile çoklu API şelale motoru
│   ├── 03-autonomous-research-agent/      # LangGraph + Pydantic ile otonom şirket araştırmacısı
│   └── 04-event-driven-crm-sync/          # Idempotent çift yönlü CRM senkronizasyon işçisi
└── benchmarks/
    └── enrichment-latency-cost-matrix.md
```

---

## Kapsamlı Müfredat İçeriği

### Modül 1: İlk Prensipler ve Gelir Mimarisi

> *"Ölçemediğiniz şeyi yönetemezsiniz; modelleyemediğiniz şeyi otomatikleştiremezsiniz."*  
> — **Peter Drucker** (Sistem Mühendisliği Yorumu)

* **1.1. [İdeal Müşteri Profili (ICP) ve TAM'ın Matematiksel Modellemesi](docs/01-ilk-prensipler-ve-gelir-mimarisi/01-icp-ve-tam-veri-modelleme.md):** Pazar segmentasyonunu sözel tanımlardan çıkarıp; çalışan sayısı, teknoloji yığını, büyüme hızı, departman bütçesi ve düzenleyici gereksinimler gibi çok boyutlu vektör uzayında tanımlama.
* **1.2. [Huniden (Funnel) Döngüye (Flywheel) Geçiş](docs/01-ilk-prensipler-ve-gelir-mimarisi/02-olay-gudumlu-gelir-donguleri.md):** Geleneksel lineer pazarlama hunilerinin veri kaybı üreten darboğazları ve olay güdümlü (Event-Driven) mikro servis mimarisinin gelir operasyonlarına uyarlanması.
* **1.3. [Modern GTM Veri Yığını (Modern GTM Data Stack)](docs/01-ilk-prensipler-ve-gelir-mimarisi/03-gtm-veri-ambari-semasi.md):** Kayıt Sistemi (CRM - Salesforce/HubSpot) ile Etkileşim Sistemi (Engagement) arasına konumlandırılan Merkezi Veri Ambarı (Snowflake/BigQuery/PostgreSQL) ve Tersine ETL (Reverse ETL) mimarisi.

### Modül 2: Sinyal Mühendisliği ve Veri Toplama

> *"Bilgi güçtür; ancak bağlamından koparılmış veri yalnızca gürültüdür."*  
> — **Nate Silver** (*The Signal and the Noise*)

* **2.1. [Sinyal Taksonomisi (Birinci, İkinci ve Üçüncü Taraf Sinyaller)](docs/02-sinyal-muhendisligi-ve-veri-toplama/01-aktif-ve-pasif-sinyal-taksonomisi.md):**
  * *Birinci Taraf (1P):* Ürün içi kullanım telemetrisi (Product-Led Growth), dokümantasyon okuma süresi, fiyatlandırma sayfası ziyaretleri.
  * *İkinci Taraf (2P):* G2/Capterra kategori incelemeleri, topluluk forumları (Discord, Slack, Reddit) ve ortak ekosistem etkileşimleri.
  * *Üçüncü Taraf (3P):* İş ilanları (örneğin bir şirketin "Data Engineer" veya "SOC2" ilanı açması), DNS/MX kayıt değişiklikleri, SSL sertifika yenilemeleri, açık kaynak depo yıldız/fork artışları ve finansal bildirimler.
* **2.2. [Dayanıklı Web Kazıma Mimarisi (Resilient Scraping)](docs/02-sinyal-muhendisligi-ve-veri-toplama/02-dayanikli-web-kazima-ve-anti-bot.md):** Headless tarayıcı otomasyonu (`Playwright`), TLS parmak izi (fingerprinting) yönetimi, konut tipi (residential) proxy rotasyonu, hız sınırlama (rate-limiting) ve yapılandırılmamış DOM ağaçlarından LLM destekli yapılandırılmış veri çıkarımı.
* **2.3. [Değişiklik Veri Yakalama (Change Data Capture - CDC)](docs/02-sinyal-muhendisligi-ve-veri-toplama/03-change-data-capture-ve-izleme.md):** Hedef şirketlerin web sitelerindeki, fiyatlandırma tablolarındaki ve yönetim kadrolarındaki değişiklikleri periyodik hash karşılaştırmalarıyla tespit eden izleme servisleri.

### Modül 3: Veri Zenginleştirme ve Kimlik Çözümleme (Entity Resolution)

> *"Çöp girerse, çöp çıkar (Garbage In, Garbage Out). Yapay zeka çağında kalitesiz veri, yalnızca daha ikna edici halüsinasyonlar üretir."*  
> — **George Fuechsel**

* **3.1. [Kimlik Çözümleme (Entity Resolution) ve Altın Kayıt (Golden Record)](docs/03-veri-zenginlestirme-ve-kimlik-cozumleme/01-entity-resolution-ve-golden-record.md):** Farklı kaynaklardan gelen tutarsız kayıtların (örneğin; `acme.io`, `Acme Corp.`, `linkedin.com/company/acme-inc`) bulanık eşleştirme (Fuzzy Matching - Jaro-Winkler, Levenshtein mesafesi) ve deterministik anahtarlar kullanılarak tek bir merkezi varlık altında birleştirilmesi.
* **3.2. [Şelale Zenginleştirme (Waterfall Enrichment) Algoritmaları](docs/03-veri-zenginlestirme-ve-kimlik-cozumleme/02-waterfall-enrichment-algoritmalari.md):** Bir karar vericinin doğrulanmış e-posta adresini veya şirket gelir bilgisini bulmak için; birim maliyeti $0.001 olan kaynaktan başlayıp yalnızca `NULL` veya düşük güven skoru dönen kayıtları $0.05 maliyetli üst seviye sağlayıcılara aktaran asenkron karar ağaçları.
* **3.3. [Kriptografik ve Protokol Seviyesinde Doğrulama](docs/03-veri-zenginlestirme-ve-kimlik-cozumleme/03-veri-hijyeni-ve-smtp-dogrulama.md):** E-posta adreslerinin sözdizimi kontrolü, MX kaydı sorgulaması, Catch-All (tümünü yakala) sunucu tespiti ve SMTP `RCPT TO` el sıkışma simülasyonları ile geri dönme (bounce) oranının %1'in altına indirilmesi.

### Modül 4: Otonom Ajan Orkestrasyonu

> *"Yapay zeka insanın yerini almayacak; ancak yapay zeka sistemleri inşa eden mühendisler, manuel çalışan ekiplerin yerini alacak."*  
> — **Karim Lakhani** (Harvard Business School)

* **4.1. [Derin Araştırma Ajanları (Deep Research Agents)](docs/04-otonom-ajan-orkestrasyonu/01-derin-arastirma-ajanlari-rag.md):** Bir şirket alan adı tetiklendiğinde; şirketin son 10-K/faaliyet raporunu, kurucularının podcast transkriptlerini, teknik blog yazılarını ve son haberlerini otonom olarak tarayıp vektör veritabanına indeksleyen çok adımlı RAG (Retrieval-Augmented Generation) mimarisi.
* **4.2. [Şablonların Ölümü ve Bağlamsal Sentez](docs/04-otonom-ajan-orkestrasyonu/02-baglamsal-mesaj-sentezi.md):** `Merhaba {{FirstName}}, {{CompanyName}} şirketindeki {{Title}} rolünüzü gördüm` biçimindeki ilkel şablonlar yerine; yakalanan teknik sinyal ile ürünün sunduğu değer önerisi arasında mantıksal köprü kuran çok katmanlı zincirleme düşünce (Chain-of-Thought) prompt mimarisi.
* **4.3. [Yargıç Olarak LLM (LLM-as-a-Judge) ve Koruma Bariyerleri](docs/04-otonom-ajan-orkestrasyonu/03-llm-as-a-judge-ve-guardrails.md):** Üretilen her iletişim taslağının dışarı gönderilmeden önce ikinci bir denetleyici model tarafından *olgusal doğruluk (grounding)*, *kurumsal ton*, *spam tetikleyici kelime analizi* ve *karakter sınırı* açısından puanlanması; eşik değerin altında kalan çıktıların otomatik reddedilmesi.

### Modül 5: Teslimat Altyapısı ve İtibar Yönetimi

> *"En gelişmiş yapay zeka ajanını da inşa etseniz, ürettiği mesaj alıcının birincil gelen kutusuna (Primary Inbox) düşmüyorsa sisteminizin verimi sıfırdır."*  
> — **GTM Altyapı Kuralı**

* **5.1. [E-posta İletilebilirlik (Deliverability) Kriptografisi](docs/05-teslimat-altyapisi-ve-itibar-yonetimi/01-kriptografik-eposta-kimlik-dogrulama.md):** SPF (Sender Policy Framework), DKIM (DomainKeys Identified Mail) açık/özel anahtar imzalama ve DMARC (Domain-based Message Authentication, Reporting, and Conformance) politikalarının sıfır hata ile yapılandırılması.
* **5.2. [İkincil Alan Adı İzolasyonu (Secondary Domain Isolation)](docs/05-teslimat-altyapisi-ve-itibar-yonetimi/02-ikincil-alan-adi-izolasyonu-ve-warmup.md):** Ana kurumsal alan adının (`sirket.com`) gönderici itibarını (Sender Reputation) korumak amacıyla; benzer alan adları (`get-sirket.com`, `sirket-hq.com`) üzerinde dağıtık posta sunucuları kurma, SPF/DKIM hizalama ve algoritmik ısındırma (warm-up) protokolleri.
* **5.3. [Çok Kanallı Durum Makineleri (Stateful Multi-Channel Machines)](docs/05-teslimat-altyapisi-ve-itibar-yonetimi/03-cok-kanalli-durum-makineleri.md):** E-posta, profesyonel ağ mesajlaşmaları ve telefon/sosyal etkileşimleri tek bir sonlu durum makinesi (Finite State Machine) içinde yönetme; bir kanaldan yanıt geldiğinde diğer tüm kanallardaki bekleyen kuyrukları milisaniyeler içinde iptal etme.

### Modül 6: Gelir Analitiği ve Atış Kontrolü (Attribution)

> *"Korelasyon nedensellik değildir; özellikle çok temaslı B2B satış döngülerinde."*  
> — **Edward Tufte** (Veri Görselleştirme ve Analitik İlkesi)

* **6.1. [Çok Temaslı Atribüsyon (Multi-Touch Attribution) Modelleri](docs/06-gelir-analitigi-ve-atis-kontrolu/01-cok-temasli-atribusyon-modelleri.md):** Bir kurumsal müşterinin ilk sinyalin yakalanmasından sözleşme imzalanmasına kadar geçen süreçteki temas noktalarının (First-Touch, Last-Touch, Time-Decay, Markov Zincirleri) ağırlıklandırılması.
* **6.2. [Kapalı Devre Puanlama Optimizasyonu (Closed-Loop Lead Scoring)](docs/06-gelir-analitigi-ve-atis-kontrolu/02-kapali-devre-lead-scoring-optimizasyonu.md):** CRM üzerinde "Kazanıldı (Closed-Won)" ve "Kaybedildi (Closed-Lost)" olarak işaretlenen fırsatların geriye dönük analiz edilerek; hangi sinyal kombinasyonlarının yüksek dönüşüm ürettiğinin lojistik regresyon veya gradyan artırma (XGBoost) modelleriyle sürekli güncellenmesi.

---

## Uygulamalı Mühendislik Laboratuvarları (Labs)

Müfredatın teorik temellerini üretime hazır koda dönüştürmek için tasarlanmış dört temel mühendislik projesi:

| Laboratuvar | Odak Alanı | Temel Teknoloji Yığını | Mimari Çıktı |
| :--- | :--- | :--- | :--- |
| [**`01-intent-signal-scraper`**](labs/01-intent-signal-scraper/README.md) | Sinyal Mühendisliği | `Python`, `Playwright`, `Redis Streams`, `BeautifulSoup` | Hedef şirketlerin kariyer sayfalarını ve teknoloji yığınlarını izleyip yeni sinyal oluştuğunda olay yayınlayan asenkron daemon. |
| [**`02-waterfall-enrichment-engine`**](labs/02-waterfall-enrichment-engine/README.md) | Veri Zenginleştirme | `Python`, `asyncio`, `httpx`, `PostgreSQL`, `Redis` | 4 farklı veri sağlayıcı API'yi maliyet/doğruluk sırasına göre sorgulayan, önbellekli ve hız sınırı korumalı şelale motoru. |
| [**`03-autonomous-research-agent`**](labs/03-autonomous-research-agent/README.md) | Ajan Orkestrasyonu | `LangGraph`, `Pydantic`, `OpenAI/Anthropic API`, `BM25` | Verilen alan adını analiz eden, yapılandırılmış şirket profili çıkaran ve `LLM-as-a-Judge` onayından geçen mesaj üreten ajan. |
| [**`04-event-driven-crm-sync`**](labs/04-event-driven-crm-sync/README.md) | Sistem Entegrasyonu | `FastAPI`, `SQLite/PostgreSQL`, `Pydantic`, `Webhook` | Zenginleştirilmiş verileri idempotent anahtarlarla CRM'e yazan, yarış durumlarını (race condition) kilitleyen senkronizasyon işçisi. |

> **Performans ve Maliyet Karşılaştırması:** Tekil sağlayıcı ile 4 katmanlı şelale zenginleştirme mimarisinin gecikme, kapsama ve doğrulanmış kayıt maliyeti analizini [Enrichment Latency & Cost Matrix](benchmarks/enrichment-latency-cost-matrix.md) raporunda inceleyebilirsiniz.

### Hızlı Başlangıç ve Test Doğrulaması

Tüm laboratuvarlar dış API anahtarı veya harici veritabanı gerektirmeden yerel ortamda uçtan uca çalıştırılabilir ve test edilebilir:

```bash
# Lab 1: Sinyal Yakalayıcı (CDC + Intent Scoring)
cd labs/01-intent-signal-scraper && python demo.py && python -m pytest -v

# Lab 2: Şelale Zenginleştirme Motoru (4-Tier Waterfall + Circuit Breaker)
cd ../02-waterfall-enrichment-engine && python demo.py && python -m pytest -v

# Lab 3: Otonom Araştırma Ajanı (Hybrid RAG + LLM-as-a-Judge)
cd ../03-autonomous-research-agent && python demo.py && python -m pytest -v

# Lab 4: Olay Güdümlü CRM Senkronizasyonu (FastAPI + Idempotency + DLQ)
cd ../04-event-driven-crm-sync && python demo.py && python -m pytest -v
```

---

## Evrimsel Perspektif: Satış Operasyonlarının Dönüşümü

| Dönem | Baskın Paradigma | Darboğaz | Çözüm Mimarisi |
| :--- | :--- | :--- | :--- |
| **1. Nesil (2000–2012)** | Manuel CRM ve Soğuk Arama | İnsan kapasitesi ve veri eksikliği | Dijital rehberler ve manuel veri girişi |
| **2. Nesil (2013–2021)** | Sales Engagement ve Hacim Otomasyonu | Düşük yanıt oranları ve spam filtreleri | Statik e-posta dizileri (Cadences) ve toplu gönderim |
| **3. Nesil (2022–2024)** | No-Code Otomasyon ve İlk LLM Denemeleri | Kırılgan iş akışları ve halüsinasyonlar | Webhook bağlayıcıları ve basit prompt şablonları |
| **4. Nesil (2025+)** | **GTM Engineering (Otonom Gelir Sistemleri)** | Mimari karmaşıklık ve sinyal gürültüsü | **Olay güdümlü veri boru hatları, şelale zenginleştirme ve deterministik ajanlar** |

---

## Önerilen Okuma ve Kaynak Listesi

* **Sistem ve Veri Mühendisliği:** *Designing Data-Intensive Applications* — Martin Kleppmann (Olay güdümlü mimari, idempotency ve veri akışı temelleri için).
* **Analitik ve Sinyal Teorisi:** *The Signal and the Noise* — Nate Silver (Gürültülü veri yığınlarından anlamlı olasılıklar çıkarma metodolojisi için).
* **Büyüme ve Ölçekleme:** *Hacking Growth* — Sean Ellis & Morgan Brown (Deneysel büyüme döngüleri ve metrik optimizasyonu için).
* **Ajan Sistemleri:** *Building Effective Agents* — Anthropic Engineering Research (Otonom iş akışları, yönlendiriciler ve değerlendirici-iyileştirici döngüler için).

---

## Katkıda Bulunma ve Lisans

Bu müfredat, modern gelir mühendisliği pratiklerini açık kaynak standartlarında geliştirmek amacıyla oluşturulmuştur. Yeni sinyal kaynakları, zenginleştirme algoritmaları veya ajan mimarisi iyileştirmeleri için Pull Request gönderebilirsiniz.

**Lisans:** [MIT License](LICENSE)

---

<p align="center">
  <em>“İnsan bu dünyaya ilim ve dua vasıtasıyla tekemmül etmek için gelmiştir.”</em><br>
  <sub>— Bediüzzaman Said Nursî</sub>
</p>
