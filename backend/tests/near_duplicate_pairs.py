"""Calibration pairs for G 5.1 (app/services/near_duplicate.py): quiz
questions in the style the app writes. REPEATS ask the same thing (same
correct answer); DIFFERENT are on the same topic but ask something else."""

REPEATS = [
    (("Đơn vị đo của lực trong hệ SI là gì?", "Niutơn (N)"), ("Trong hệ SI, lực có đơn vị đo là gì?", "Niutơn (N)")),
    (("Theo định luật II Newton, gia tốc của vật tỉ lệ thuận với đại lượng nào?", "Lực tác dụng"),
     ("Theo định luật II Newton, gia tốc của một vật tỉ lệ thuận với đại lượng nào sau đây?", "Lực tác dụng")),
    (("Công thức tính vận tốc trong chuyển động thẳng biến đổi đều là gì?", "v = v0 + at"),
     ("Công thức vận tốc của chuyển động thẳng biến đổi đều là công thức nào?", "v = v0 + at")),
    (("Nước có thể hòa tan nhiều chất là nhờ tính chất nào của phân tử nước?", "Tính phân cực"),
     ("Nhờ tính chất nào của phân tử nước mà nước có thể hòa tan nhiều chất?", "Tính phân cực")),
    (("Liên kết hydrogen được hình thành giữa nguyên tử H và nguyên tử nào?", "Nguyên tử có độ âm điện lớn"),
     ("Liên kết hydrogen hình thành giữa nguyên tử H với loại nguyên tử nào?", "Nguyên tử có độ âm điện lớn")),
    (("Thủ đô của Việt Nam là thành phố nào?", "Hà Nội"), ("Thành phố nào là thủ đô của Việt Nam?", "Hà Nội")),
    (("Đạo hàm của hàm số y = x^2 là gì?", "2x"), ("Đạo hàm của hàm số y = x^2 bằng bao nhiêu?", "2x")),
    (("Trong tế bào, bào quan nào thực hiện chức năng hô hấp tế bào?", "Ti thể"),
     ("Bào quan nào trong tế bào thực hiện chức năng hô hấp tế bào?", "Ti thể")),
    (("Quá trình quang hợp diễn ra chủ yếu ở bào quan nào?", "Lục lạp"),
     ("Quang hợp diễn ra chủ yếu ở bào quan nào của tế bào thực vật?", "Lục lạp")),
    (("Gia tốc rơi tự do gần mặt đất có giá trị xấp xỉ bằng bao nhiêu?", "9,8 m/s^2"),
     ("Giá trị xấp xỉ của gia tốc rơi tự do gần mặt đất là bao nhiêu?", "9,8 m/s^2")),
    (("Từ nào sau đây đồng nghĩa với từ 'happy'?", "glad"), ("Từ nào đồng nghĩa với 'happy'?", "glad")),
    (("Phương trình x^2 - 5x + 6 = 0 có các nghiệm là gì?", "x = 2 và x = 3"),
     ("Các nghiệm của phương trình x^2 - 5x + 6 = 0 là gì?", "x = 2 và x = 3")),
]

DIFFERENT = [
    (("Đơn vị đo của lực trong hệ SI là gì?", "Niutơn (N)"), ("Đơn vị đo của công trong hệ SI là gì?", "Jun (J)")),
    (("Theo định luật II Newton, gia tốc của vật tỉ lệ thuận với đại lượng nào?", "Lực tác dụng"),
     ("Theo định luật II Newton, gia tốc của vật tỉ lệ nghịch với đại lượng nào?", "Khối lượng")),
    (("Công thức tính vận tốc trong chuyển động thẳng biến đổi đều là gì?", "v = v0 + at"),
     ("Công thức tính quãng đường trong chuyển động thẳng biến đổi đều là gì?", "s = v0t + at^2/2")),
    (("Quá trình quang hợp diễn ra chủ yếu ở bào quan nào?", "Lục lạp"),
     ("Sản phẩm chính của quá trình quang hợp là gì?", "Glucose và oxygen")),
    (("Trong tế bào, bào quan nào thực hiện chức năng hô hấp tế bào?", "Ti thể"),
     ("Trong tế bào, bào quan nào thực hiện chức năng tổng hợp protein?", "Ribosome")),
    (("Đạo hàm của hàm số y = x^2 là gì?", "2x"), ("Đạo hàm của hàm số y = x^3 là gì?", "3x^2")),
    (("Phương trình x^2 - 5x + 6 = 0 có các nghiệm là gì?", "x = 2 và x = 3"),
     ("Phương trình x^2 - 4 = 0 có các nghiệm là gì?", "x = 2 và x = -2")),
    (("Giá trị lớn nhất của hàm số trên đoạn [0; 2] là bao nhiêu?", "4"),
     ("Giá trị nhỏ nhất của hàm số trên đoạn [0; 2] là bao nhiêu?", "0")),
    (("Liên kết hydrogen được hình thành giữa nguyên tử H và nguyên tử nào?", "Nguyên tử có độ âm điện lớn"),
     ("Liên kết hydrogen có vai trò gì đối với cấu trúc của phân tử sinh học?", "Duy trì cấu trúc")),
    (("Từ nào sau đây đồng nghĩa với từ 'happy'?", "glad"), ("Từ nào sau đây trái nghĩa với từ 'happy'?", "sad")),
    (("Thủ đô của Việt Nam là thành phố nào?", "Hà Nội"), ("Thủ đô của Pháp là thành phố nào?", "Paris")),
    (("Gia tốc rơi tự do gần mặt đất có giá trị xấp xỉ bằng bao nhiêu?", "9,8 m/s^2"),
     ("Vật rơi tự do có vận tốc ban đầu bằng bao nhiêu?", "0")),
]
