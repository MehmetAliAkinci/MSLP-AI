"""Offline presentation of recorded UWB evidence."""


def render(name, result):
    lines = [
        f"UWB kayıt analizi | {name}",
        f"En az üç kullanılabilir anchor içeren paketler: {result['sufficient_packets']}/{result['total_packets']}",
        f"Son UWB durumu: {result['last_uwb_status'] or 'Kayıt yok'}",
    ]
    gap = result["seconds_since_valid_at_last_uwb_record"]
    if not result["recorded_last_estimate"]:
        lines.append("Geçerli koordinat kaydı bulunamadı.")
    elif gap is not None:
        lines.append(f"Son geçerli koordinat ile son UWB kaydı arasındaki süre: {gap:.3f} s")
    else:
        lines.append("Zaman damgaları arasındaki fark doğrulanamadı.")
    lines.append({
        "NO_DATA": "Girdi dosyasındaki UWB kayıtlarını kontrol edin.",
        "NONE": "Önce anchor bağlantılarını ve senkronizasyonu kontrol edin.",
        "PARTIAL": "Eksik paketlerde hangi anchor ölçümlerinin kaybolduğunu inceleyin.",
        "ALL": "Tüm paketler sayı koşulunu sağlıyor. Konum doğruluğu ayrıca ölçülmelidir.",
    }[result["three_anchor_coverage"]])
    return "\n".join(lines)
