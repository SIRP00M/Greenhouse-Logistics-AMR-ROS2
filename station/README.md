# AMR Station (ขั้นแรก: ตั้งค่าเครือข่ายหุ่น)

## บน Pi (ครั้งเดียว)

คัดลอกโฟลเดอร์ `station` ไปที่ Pi แล้วรัน (รหัสเป็นตัวอักษรหรือตัวเลข 8 ตัวขึ้นไป)

    sudo bash install_agent.sh

## บนคอม

ครั้งแรก: `python -m pip install -r station/requirements.txt`

จากนั้นดับเบิลคลิก `start.bat` แล้วใส่ `poom.local` หรือ IP ของ Pi กับรหัสจับคู่

## ข้อจำกัด

- ส่งข้อมูลเป็น HTTP ไม่เข้ารหัส ใช้กับ Wi-Fi ที่ไว้ใจได้เท่านั้น
- ห้ามเปลี่ยนเครือข่ายตอนหุ่นทำงาน โปรแกรมตรวจได้เฉพาะ service `amr` ไม่เห็นการรัน `ros2 launch` เอง
- ยังไม่ได้ตั้งค่าสาย LAN (`eth0` บน Pi ยังเป็น unmanaged)

## ทดสอบ

    python -m unittest discover station
