# K3 · Sensör uyuşmazlığı ve toparlanma

- Sorumlu Mehmet Ali. Hedef feat/k3-fault-isolation. Yerel feature/physical 38bf51f. Git yazma ve DNS engeli nedeniyle ayrı yama hazırlanacak.
- Bağımlılık · feat-k3-sensor-evidence ve K2 85680e6. K2 kararını koru. Üç farklı kanıtla yön değerlendirmesi yap. Eksik bilgi, tutarsızlık, şüpheli taraf ve toparlanmayı ayır.
- Kabul · Her sensör için ters yön, komutsuz hareket, tek kanal, tekrarlı kayıt, zaman kesintisi, kaynak ayrımı ve yeniden açılış. Fiziksel teşhis veya donanım komutu yok.

## Verification

- K3 reports direction votes, suspected wheel or sensor, advisory trust and recovery separately from K2. SQLite replay requires the same session ID. Replaying the conflict and recovery demo twice kept two events and camera trust 0.84.
- feature/physical working tree, python -m unittest -q ran 295 tests, OK (3 skipped).
- K2 85680e6 with K3 files, python -m unittest -q tests.test_k3_faults tests.test_k3_evidence tests.test_wheel_advisor.WheelEvidenceTests ran 22 tests, OK.
- Synthetic only. No Pi, motor commands, filter weight changes or physical recovery validation. Verify mounting, camera direction and encoder mapping before using real data.
