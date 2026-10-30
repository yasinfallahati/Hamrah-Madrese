#!/usr/bin/env bash
set -euo pipefail

echo "=== وضعیت فعلی ==="
lsblk -o NAME,SIZE,FSTYPE,LABEL,MOUNTPOINT /dev/nvme0n1 /dev/nvme1n1
echo
sudo parted -s /dev/nvme0n1 unit GiB print free
echo

echo "روی درایو سیستم (SK Hynix) حدود 294 گیگ فضای پارتیشن‌نشده وجود دارد."
echo "این اسکریپت پارتیشن root (/dev/nvme0n1p6) را تا انتهای دیسک بزرگ می‌کند."
echo
read -r -p "ادامه بدم؟ (yes/no): " ans
[[ "$ans" == "yes" ]] || { echo "لغو شد."; exit 0; }

# Grow partition 6 to 100% of disk (GPT)
echo ">>> در حال بزرگ کردن پارتیشن..."
sudo growpart /dev/nvme0n1 6

echo ">>> در حال بزرگ کردن فایل‌سیستم ext4..."
sudo resize2fs /dev/nvme0n1p6

echo
echo "=== نتیجه ==="
df -h /
lsblk -o NAME,SIZE,FSTYPE,MOUNTPOINT /dev/nvme0n1
echo "تمام."
