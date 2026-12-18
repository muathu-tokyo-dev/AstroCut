"""Graphic layers in bottom-to-top paint order. A base entry uses the original clip style."""
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QFont
from PyQt6.QtWidgets import (QWidget,QListWidget,QListWidgetItem,QToolButton,QMenu,
    QHBoxLayout,QVBoxLayout,QDoubleSpinBox,QFormLayout,QPlainTextEdit,QFontComboBox,
    QPushButton,QColorDialog,QDialog,QDialogButtonBox,QLabel)
from ..model import new_id


def append_layer(c,kind,points=None):
    if not c.graphic_layers:
        c.graphic_layers.append(dict(base=True, kind=c.kind, id=new_id()))
    text = kind=="text"
    style = {"text":"New Text"} if text else {"shape":kind}
    if points:
        style.update(shape_points=points,shape_w=1.,shape_h=1.)
    c.graphic_layers.append(dict(kind="text" if text else "shape",style=style,id=new_id()))


class LayerStack(QWidget):
    def __init__(self,s,c):
        super().__init__()
        self.s,self.c = s,c
        v = QVBoxLayout(self)
        v.setContentsMargins(0,4,0,4)
        row = QHBoxLayout()
        v.addLayout(row)
        row.addWidget(QLabel("Graphic Layers"))
        row.addStretch()
        def action(text,tip,fn):
            b=QToolButton()
            b.setText(text)
            b.setToolTip(tip)
            b.clicked.connect(lambda:fn())
            row.addWidget(b)
            return b
        add=action("+","New Layer",lambda:None)
        menu=QMenu(add)
        for label,k in (("Text","text"),("Rectangle","rect"),("Ellipse","ellipse"),("Pen Path","path")):
            menu.addAction(label, lambda checked=False,kind=k:self.add(kind))
        add.setMenu(menu)
        add.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        action("↑","Bring Forward",lambda:self.move(1))
        action("↓","Send Backward",lambda:self.move(-1))
        action("Group","Group selected layers or ungroup",self.group)
        action("Edit","Layer Properties",self.edit)
        action("−","Delete Layer",self.remove)
        self.list=QListWidget()
        self.list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.list.setFixedHeight(92)
        self.list.itemDoubleClicked.connect(lambda _:self.edit())
        self.list.itemChanged.connect(self.toggle)
        v.addWidget(self.list)
        self.refresh()

    def refresh(self,index=None):
        self.list.blockSignals(True)
        self.list.clear()
        layers = self.c.graphic_layers
        for item in reversed(layers):
            style = item.get("style",{})
            name = ("Base · "+self.c.name if item.get("base") else
                    style.get("text",style.get("shape","Layer")).split("\n")[0])
            node=QListWidgetItem(("▣  " if item.get("group") else "")+name)
            node.setCheckState(Qt.CheckState.Unchecked if item.get("hidden") else Qt.CheckState.Checked)
            self.list.addItem(node)
        self.list.setVisible(bool(layers))
        if layers:
            self.list.setCurrentRow(0 if index is None else len(layers)-1-index)
        self.list.blockSignals(False)

    def add(self,kind):
        if kind=="path":
            self.s.pen_graphic=self.c.id
            self.s.pen_effect=None
            self.s.set_tool("pen")
            self.s.message.emit("Draw in Program and press Enter to close the path.",4000)
            return
        append_layer(self.c,kind)
        self.s.commit()
        self.refresh()
        if kind=="text":
            self.edit()

    def indices(self):
        layers=self.c.graphic_layers
        ids={len(layers)-1-k.row() for k in self.list.selectedIndexes()}
        groups={layers[i].get("group") for i in ids}-{None}
        return sorted(ids|{i for i,x in enumerate(layers) if x.get("group") in groups})

    def toggle(self,node):
        layers=self.c.graphic_layers
        item=layers[-1-self.list.row(node)]
        for x in layers:
            if x is item or (item.get("group") and x.get("group")==item["group"]):
                x["hidden"]=node.checkState()==Qt.CheckState.Unchecked
        self.s.commit()
        self.refresh(layers.index(item))

    def group(self):
        ids=self.indices()
        if len(ids)<2:
            return
        layers=self.c.graphic_layers
        group=None if layers[ids[0]].get("group") and len({layers[i].get("group") for i in ids})==1 else new_id()
        for i in ids:
            layers[i]["group"]=group
        self.s.commit()
        self.refresh(ids[0])

    def move(self,d):
        ids=self.indices()
        layers=self.c.graphic_layers
        if not ids or ids[0]+d<0 or ids[-1]+d>=len(layers):
            return
        for i in (reversed(ids) if d>0 else ids):
            layers[i],layers[i+d]=layers[i+d],layers[i]
        self.s.commit()
        self.refresh(ids[0]+d)

    def remove(self):
        ids=self.indices()
        if not ids:
            return
        items=[x for i,x in enumerate(self.c.graphic_layers) if i not in ids or x.get("base")]
        self.c.graphic_layers=items if len(items)>1 else []
        self.s.commit()
        self.refresh()

    def edit(self):
        i=len(self.c.graphic_layers)-1-self.list.currentRow()
        if not 0<=i<len(self.c.graphic_layers):
            return
        layer=self.c.graphic_layers[i]
        dlg=QDialog(self)
        dlg.setWindowTitle("Layer Properties")
        form=QFormLayout(dlg)
        controls={}
        style=dict(layer.get("style",{}))
        def numeric(key,title,default,lo,hi,unit=1):
            b=QDoubleSpinBox()
            b.setRange(lo,hi)
            b.setValue((layer if key in ("x","y") else style).get(key,default)*unit)
            controls[key]=lambda:b.value()/unit
            form.addRow(title,b)
        numeric("x","X offset (%)",0,-100,100,100)
        numeric("y","Y offset (%)",0,-100,100,100)
        if layer.get("base"):
            form.addRow(QLabel("Use the style controls below the layer list to edit the base."))
        else:
            text=layer["kind"]=="text"
            if text:
                te=QPlainTextEdit(style["text"])
                form.addRow("Text",te)
                controls["text"]=te.toPlainText
                font=QFontComboBox()
                font.setCurrentFont(QFont(style.get("font_family","Arial")))
                form.addRow("Font",font)
                controls["font_family"]=lambda:font.currentFont().family()
                numeric("font_size","Size",72,6,600)
                numeric("paragraph_width","Paragraph Width (%)",0,0,100,100)
            else:
                numeric("shape_w","Width (%)",.4,1,200,100)
                numeric("shape_h","Height (%)",.15,1,200,100)
            key="color" if text else "fill"
            b=QPushButton(style.get(key,"#ffffff" if text else "#2d8ceb"))
            def pick():
                color=QColorDialog.getColor(QColor(b.text()),dlg)
                if color.isValid():
                    b.setText(color.name())
            b.clicked.connect(pick)
            form.addRow("Fill",b)
            controls[key]=b.text
        flags=QDialogButtonBox.StandardButton
        buttons=QDialogButtonBox(flags.Ok|flags.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        form.addRow(buttons)
        if dlg.exec():
            for k in ("x","y"):
                delta=controls.pop(k)()-layer.get(k,0.)
                for j in self.indices():
                    item=self.c.graphic_layers[j]
                    item[k]=item.get(k,0.)+delta
            if not layer.get("base"):
                style.update({k:fn() for k,fn in controls.items()})
                layer["style"]=style
            self.s.commit()
            self.refresh(i)
