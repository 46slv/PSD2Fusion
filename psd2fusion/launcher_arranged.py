"""Minimal local PSD2Fusion UI; no Adobe/Resolve installation or network calls."""
from __future__ import annotations
import json,os,queue,subprocess,sys,threading,tkinter as tk
from pathlib import Path
from tkinter import ttk,filedialog,messagebox

class App:
    def __init__(self,root):
        self.root=root;root.title('PSD2Fusion Arranged');root.geometry('680x410');root.minsize(560,320)
        self.source=tk.StringVar();self.output=tk.StringVar();self.status=tk.StringVar(value='PSDファイルまたはフォルダを選択');self.q=queue.Queue();self.busy=False
        frame=ttk.Frame(root,padding=16);frame.pack(fill='both',expand=True);frame.columnconfigure(1,weight=1);frame.rowconfigure(4,weight=1)
        ttk.Label(frame,text='PSD').grid(row=0,column=0,sticky='w',pady=5);ttk.Entry(frame,textvariable=self.source).grid(row=0,column=1,sticky='ew');ttk.Button(frame,text='ファイル',command=lambda:self.pick(False)).grid(row=0,column=2,padx=(6,0));ttk.Button(frame,text='フォルダ',command=lambda:self.pick(True)).grid(row=0,column=3,padx=(6,0))
        ttk.Label(frame,text='出力先').grid(row=1,column=0,sticky='w',pady=5);ttk.Entry(frame,textvariable=self.output).grid(row=1,column=1,columnspan=2,sticky='ew');ttk.Button(frame,text='選択',command=self.pickout).grid(row=1,column=3,padx=(6,0))
        self.go=ttk.Button(frame,text='変換',command=self.start);self.go.grid(row=2,column=3,sticky='e',pady=8);ttk.Label(frame,textvariable=self.status,wraplength=500).grid(row=2,column=0,columnspan=3,sticky='w');self.log=tk.Text(frame,height=13,wrap='word',state='disabled');self.log.grid(row=4,column=0,columnspan=4,sticky='nsew');ttk.Button(frame,text='出力フォルダを開く',command=self.openout).grid(row=5,column=0,columnspan=4,sticky='e',pady=(8,0));root.protocol('WM_DELETE_WINDOW',self.close);root.after(200,self.poll)
    def pick(self,folder):
        if self.busy:return
        v=filedialog.askdirectory() if folder else filedialog.askopenfilename(filetypes=[('PSD','*.psd')]);
        if v:self.source.set(v);self.output.set(str((Path(v) if folder else Path(v).parent)/'Fusion'))
    def pickout(self):
        if not self.busy:
            v=filedialog.askdirectory();
            if v:self.output.set(v)
    def openout(self):
        p=Path(self.output.get());
        if p.is_dir():os.startfile(p)
    def add(self,text):self.log.configure(state='normal');self.log.insert('end',str(text)+'\n');self.log.see('end');self.log.configure(state='disabled')
    def start(self):
        if self.busy:return
        src=Path(self.source.get());out=self.output.get();
        if not self.source.get() or not src.exists() or not out:messagebox.showerror('PSD2Fusion','PSDと出力先を選択してください。');return
        self.busy=True;self.go.configure(state='disabled');self.status.set('変換中…');self.add(str(src));
        exe=str(Path(sys.executable).with_name('python.exe')) if Path(sys.executable).name.lower()=='pythonw.exe' else sys.executable;cmd=[exe,'-B','-m','psd2fusion.practical_arranged',str(src),'-o',out]
        def worker():
            try:
                env=dict(os.environ,PYTHONIOENCODING='utf-8');p=subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace',env=env,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0));
                for line in p.stdout:
                    try:
                        x=json.loads(line);s=x.get('status');self.q.put(('line',('完了' if s=='converted' else '既存結果を再利用' if s=='reused' else '要確認')+'  '+str(x.get('arranged_comp',x.get('output',x.get('source',''))))+' '+str(x.get('error',''))))
                    except Exception:self.q.put(('line',line.rstrip()))
                self.q.put(('done',p.wait()))
            except Exception as e:self.q.put(('line',str(e)));self.q.put(('done',1))
        threading.Thread(target=worker,daemon=True).start()
    def poll(self):
        while True:
            try:k,v=self.q.get_nowait()
            except queue.Empty:break
            if k=='line':self.add(v)
            else:self.status.set('完了' if v==0 else '一部失敗：ログを確認');self.busy=False;self.go.configure(state='normal')
        self.root.after(200,self.poll)
    def close(self):
        if self.busy:messagebox.showinfo('PSD2Fusion','変換が終了してから閉じてください。')
        else:self.root.destroy()

def main():
    r=tk.Tk();App(r);r.mainloop()
if __name__=='__main__':main()

