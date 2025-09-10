import tkinter as tk
from tkinter import filedialog, messagebox
import re
import os
import uuid

def generate_unique_uuid(existing_uuids):
    """
    既存のUUIDと重複しない新しいUUIDを生成します。
    """
    while True:
        new_uuid = str(uuid.uuid4())
        if new_uuid not in existing_uuids:
            existing_uuids.add(new_uuid)
            return new_uuid

def find_block(content, block_name):
    """
    S-expressionの括弧のネストを考慮して、指定されたブロックを抽出します。
    """
    start_index = content.find(f'({block_name}')
    if start_index == -1:
        return None, -1, -1
    
    end_index = -1
    open_parens = 0
    
    for i in range(start_index, len(content)):
        char = content[i]
        if char == '(':
            open_parens += 1
        elif char == ')':
            open_parens -= 1
        
        if open_parens == 0 and content[i-1] != ')':
            continue
        elif open_parens == 0:
            end_index = i + 1
            break
            
    if end_index == -1:
        return None, -1, -1
    
    return content[start_index:end_index], start_index, end_index

def process_files(ioc_path, sch_path, sym_path):
    # 1. .iocファイルの解析
    pin_signals = {}
    mcu_name = ""
    try:
        with open(ioc_path, 'r', encoding='utf-8') as f:
            for line in f:
                if line.startswith("Mcu.CPN="):
                    mcu_name = line.split('=')[1].strip()
                match = re.search(r"^(P[A-Z]\d{1,2})\.Signal=(.*)", line)
                if match:
                    pin_name = match.group(1)
                    signal_name = match.group(2)
                    pin_signals[pin_name] = signal_name
                match = re.search(r"^(P[A-Z]\d{1,2})\.GPIO_Label=(.*)", line)
                if match:
                    pin_name = match.group(1)
                    label_name = match.group(2)
                    pin_signals[pin_name] = label_name
                match = re.search(r"^Mcu\.Pin\d{1,2}=(P[A-Z]\d{1,2})", line)
                if match:
                    pin_name = match.group(1)
                    signal_name = pin_name
                    pin_signals[pin_name] = signal_name
                match = re.search(r"^PF0\s*\/\s*OSC_IN\.Signal=(.*)", line)
                if match:
                    pin_name = "PF0"
                    signal_name = match.group(1)
                    pin_signals[pin_name] = signal_name
    except Exception as e:
        raise RuntimeError(f".iocファイルの読み込み中にエラーが発生しました: {e}")
    if not mcu_name:
        raise ValueError("MCU名が.iocファイルから見つかりませんでした。")
    if not pin_signals:
        raise ValueError("ピンの信号情報が.iocファイルから見つかりませんでした。")

    # 2. .kicad_symファイルの解析
    symbol_pins = {}
    try:
        with open(sym_path, 'r', encoding='utf-8') as f:
            sym_content = f.read()
            pin_regex = re.compile(r'\(pin\s+.*?\s*\(name\s+\"(?P<name>[^\"]+)\".*?\)\s*\(number\s+\"(?P<num>[^\"]+)\".*?\)\s*\)', re.DOTALL)
            for match in pin_regex.finditer(sym_content):
                pin_name = match.group('name')
                pin_num = match.group('num')
                pin_name = re.sub(r'[^A-Z0-9]', '', pin_name).strip()
                if pin_name:
                    symbol_pins[pin_name] = pin_num
    except Exception as e:
        raise RuntimeError(f"シンボルライブラリファイル '{sym_path}' が見つからないか、読み込み中にエラーが発生しました: {e}")
    if not symbol_pins:
        raise ValueError("シンボルファイルから有効なピン情報が抽出できませんでした。")

    # 3. .kicad_schファイルの解析
    sch_content = ""
    try:
        with open(sch_path, 'r', encoding='utf-8') as f:
            sch_content = f.read()
    except Exception as e:
        raise RuntimeError(f"回路図ファイルの読み込み中にエラーが発生しました: {e}")
    
    # 既存のUUIDをすべて抽出
    existing_uuids = set(re.findall(r'\(uuid\s+\"([^\"]+)\"\)', sch_content))
    
    # 4. 既存のファイルから必要なブロックを抽出
    sch_version = re.search(r'\(version (\d+)\)', sch_content).group(1) if re.search(r'\(version (\d+)\)', sch_content) else "20250114"
    sch_generator = re.search(r'\(generator \"([^\"]+)\"\)', sch_content).group(1) if re.search(r'\(generator \"([^\"]+)\"\)', sch_content) else "eeschema"
    sch_generator_version = re.search(r'\(generator_version \"([^\"]+)\"\)', sch_content).group(1) if re.search(r'\(generator_version \"([^\"]+)\"\)', sch_content) else "9.0"
    
    lib_symbols_block, _, _ = find_block(sch_content, 'lib_symbols')
    if not lib_symbols_block:
        raise ValueError("回路図ファイルから (lib_symbols ...) ブロックが見つかりませんでした。")
    
    symbols_block, _, _ = find_block(sch_content, 'symbol')
    if not symbols_block:
        raise ValueError("回路図ファイルから (symbol ...) ブロックが見つかりませんでした。")
        
    placed_symbol = {}
    
    # 正規表現を修正して、より柔軟にマッチさせる
    symbol_match = re.search(r'\(symbol.*?\(lib_id\s+\"([^\"]+)\".*?\(uuid\s+\"([^\"]+)\"\)', symbols_block, re.DOTALL)
    
    if symbol_match:
        placed_symbol["lib_id"] = symbol_match.group(1)
        placed_symbol["uuid"] = symbol_match.group(2)
    else:
        raise ValueError("回路図ファイルに配置されたシンボルが見つかりませんでした。KiCadの'シンボルを配置'でMCUを置いてください。")

    # 5. 新しいS-Expressionブロックを生成
    nets_map = {pin: {"uuid": generate_unique_uuid(existing_uuids), "net_name": f"Net_{pin}_{signal}"} 
                for pin, signal in pin_signals.items() if pin in symbol_pins}
    
    new_nets_block = ["(nets"]
    for net_info in nets_map.values():
        new_nets_block.append(f"  (net (uuid \"{net_info['uuid']}\") (name \"/{net_info['net_name']}\"))")
    new_nets_block.append(")")

    new_labels_block = ["(labels"]
    label_y = 0
    for pin_name, signal_name in pin_signals.items():
        if pin_name in nets_map:
            net_uuid = nets_map[pin_name]["uuid"]
            pin_pos = (-100, label_y)
            # label_connection を追加してピン番号を明示的に紐付ける
            new_labels_block.append(f"  (label (at {pin_pos[0]} {pin_pos[1]}) (text \"{signal_name}\") (size 2 2) (justify right) (shape triangle))")
            new_labels_block.append(f"  (label_connection \"{signal_name}\" (at {pin_pos[0]} {pin_pos[1]}) (pin_ref \"{symbol_pins[pin_name]}\") (net_ref \"{nets_map[pin_name]['net_name']}\"))")
            label_y += 10
    new_labels_block.append(")")
    
    new_wires_block = ["(wires"]
    wire_y = 0
    for pin_name in nets_map:
        if pin_name in symbol_pins:
            net_uuid = nets_map[pin_name]["uuid"]
            wire_pos = (-100, wire_y)
            new_wires_block.append(f"  (wire (pts (list (at {wire_pos[0]} {wire_pos[1]}) (at {wire_pos[0] + 50} {wire_pos[1]}))) (width 0.1) (type normal))")
            new_wires_block.append(f"  (wire (pts (list (at {wire_pos[0] + 50} {wire_pos[1]}) (at -10 {wire_pos[1]}))) (width 0.1) (type normal))")
            wire_y += 10
    new_wires_block.append(")")
    
    # 6. 新しいファイル全体を再構築
    final_content = []
    final_content.append("(kicad_sch")
    final_content.append(f"  (version {sch_version})")
    final_content.append(f"  (generator \"{sch_generator}\")")
    final_content.append(f"  (generator_version \"{sch_generator_version}\")")
    
    uuid_match = re.search(r'\(uuid \"([^\"]+)\"\)', sch_content)
    if uuid_match:
        final_content.append(f"  (uuid \"{uuid_match.group(1)}\")")

    paper_match = re.search(r'\(paper \"([^\"]+)\"\)', sch_content)
    if paper_match:
        final_content.append(f"  (paper \"{paper_match.group(1)}\")")

    final_content.append("  " + lib_symbols_block.replace('\n', '\n  '))
    final_content.append("  " + symbols_block.replace('\n', '\n  '))
    
    final_content.append("  " + "\n".join(new_nets_block))
    final_content.append("  " + "\n".join(new_labels_block))
    final_content.append("  " + "\n".join(new_wires_block))
    
    final_content.append(")")

    # 7. ファイルの書き込み
    output_path = sch_path
    if os.path.exists(output_path):
        if not messagebox.askyesno("確認", f"ファイル '{output_path}' はすでに存在します。\n上書きしますか？"):
            return "キャンセルされました。"
    try:
        with open(output_path, 'w', encoding='utf-8') as f:
            f.write("\n".join(final_content))
    except Exception as e:
        raise RuntimeError(f"出力ファイルの書き込み中にエラーが発生しました: {e}")
    return "ファイルが正常に生成されました。"

# GUIの構築
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("STM32CubeMX to KiCad Schematic Generator")
        self.geometry("600x300")
        
        self.ioc_path = tk.StringVar()
        self.sch_path = tk.StringVar()
        self.sym_path = tk.StringVar()
        
        tk.Label(self, text=".iocファイル").pack(pady=5)
        tk.Entry(self, textvariable=self.ioc_path, width=70).pack()
        tk.Button(self, text="参照...", command=self.browse_ioc).pack()
        
        tk.Label(self, text="編集する.kicad_schファイル").pack(pady=5)
        tk.Entry(self, textvariable=self.sch_path, width=70).pack()
        tk.Button(self, text="参照...", command=self.browse_sch).pack()

        tk.Label(self, text="MCUシンボルライブラリファイル (.kicad_sym)").pack(pady=5)
        tk.Entry(self, textvariable=self.sym_path, width=70).pack()
        tk.Button(self, text="参照...", command=self.browse_sym).pack()
        
        tk.Button(self, text="生成", command=self.generate).pack(pady=20)
        
        self.status_label = tk.Label(self, text="", fg="blue")
        self.status_label.pack(pady=10)

    def browse_ioc(self):
        filename = filedialog.askopenfilename(filetypes=[("STM32CubeMX files", "*.ioc")])
        if filename:
            self.ioc_path.set(filename)
    
    def browse_sch(self):
        filename = filedialog.askopenfilename(filetypes=[("KiCad schematic files", "*.kicad_sch")])
        if filename:
            self.sch_path.set(filename)

    def browse_sym(self):
        filename = filedialog.askopenfilename(filetypes=[("KiCad symbol files", "*.kicad_sym")])
        if filename:
            self.sym_path.set(filename)

    def generate(self):
        ioc_path = self.ioc_path.get()
        sch_path = self.sch_path.get()
        sym_path = self.sym_path.get()

        if not ioc_path or not sch_path or not sym_path:
            messagebox.showerror("エラー", "すべてのファイルパスを指定してください。")
            return

        try:
            result = process_files(ioc_path, sch_path, sym_path)
            self.status_label.config(text=result, fg="green")
        except Exception as e:
            self.status_label.config(text=f"エラー: {e}", fg="red")
            messagebox.showerror("エラー", str(e))

if __name__ == "__main__":
    app = App()
    app.mainloop()