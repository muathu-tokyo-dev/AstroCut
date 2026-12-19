"""Graphic layers in bottom-to-top paint order. A base entry uses the original clip style."""
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QComboBox, QCheckBox
from copy import deepcopy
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
    scopeChanged = pyqtSignal(bool)
    def __init__(self,s,c):
        super().__init__()
        self.s,self.c = s,c
        v = QVBoxLayout(self)
        v.setContentsMargins(0,4,0,4)
        row = QHBoxLayout()
        v.addLayout(row)
        row.addWidget(QLabel("Layers"))
        self.back = QToolButton()
        self.back.setText("Clips")
        self.back.clicked.connect(lambda: self.s.select([]))
        row.addWidget(self.back)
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
        row = QHBoxLayout()
        v.addLayout(row)
        action("Duplicate", "Duplicate Layer", self.duplicate)
        action("Lock", "Lock or unlock selected layers", self.lock)
        row.addStretch()
        self.list=QListWidget()
        self.list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.list.setFixedHeight(106)
        self.list.itemDoubleClicked.connect(lambda _:self.edit())
        self.list.itemChanged.connect(self.toggle)
        v.addWidget(self.list)
        self.list.currentRowChanged.connect(self.select)
        self.s.graphicSelected.connect(self.sync)
        self.refresh()

    def select(self, row):
        if 0 <= row < len(self.c.graphic_layers):
            self.s.select_graphic(self.c.id, self.c.graphic_layers[-1-row]["id"])

    def sync(self, cid, lid):
        if cid != self.c.id:
            return
        for row, layer in enumerate(reversed(self.c.graphic_layers)):
            if layer["id"] == lid and self.list.currentRow() != row:
                self.list.blockSignals(True)
                self.list.setCurrentRow(row)
                self.list.blockSignals(False)

    def lock(self):
        ids = self.indices()
        if not ids or self.s.track_locked(self.c.track_id):
            return
        locked = not self.c.graphic_layers[ids[0]].get("locked")
        for i in ids:
            self.c.graphic_layers[i]["locked"] = locked
        self.s.commit()
        self.refresh(ids[0])

    def duplicate(self):
        ids = self.indices()
        if not ids or self.blocked(ids):
            return
        groups = {}
        for i in ids:
            item = deepcopy(self.c.graphic_layers[i])
            old, item["id"] = item["id"], new_id()
            if item.pop("base", False):
                from ..graphics import base_style
                item["style"] = base_style(self.c)
            if item.get("group"):
                item["group"] = groups.setdefault(item["group"], new_id())
                item["parents"] = [groups.setdefault(k, new_id()) if k else None
                                   for k in item.get("parents", [])]
            if not item.get("group"):
                item["x"] = item.get("x", 0.) + .025
            self.c.graphic_layers.append(item)
            for attr, keys in list(self.c.keyframes.items()):
                if attr.startswith(f"layer:{old}:"):
                    self.c.keyframes[attr.replace(old, item["id"], 1)] = deepcopy(keys)
        self.s.commit()
        self.refresh()

    def blocked(self, ids):
        return self.s.track_locked(self.c.track_id) or any(self.c.graphic_layers[i].get("locked") for i in ids)

    def refresh(self,index=None):
        self.list.blockSignals(True)
        self.list.clear()
        layers = self.c.graphic_layers
        for item in reversed(layers):
            style = item.get("style",{})
            name = ("Base · "+self.c.name if item.get("base") else
                    style.get("text",style.get("shape","Layer")).split("\n")[0])
            node=QListWidgetItem(("Locked  " if item.get("locked") else "") +
                                 ("▣  " * (1 + len(item.get("parents", []))) if item.get("group") else "") + name)
            node.setCheckState(Qt.CheckState.Unchecked if item.get("hidden") else Qt.CheckState.Checked)
            self.list.addItem(node)
        self.list.setVisible(bool(layers))
        self.back.setVisible(bool(layers))
        self.scopeChanged.emit(bool(layers))
        if layers:
            self.list.setCurrentRow(0 if index is None else len(layers)-1-index)
        self.list.blockSignals(False)
        if layers:
            self.select(self.list.currentRow())

    def add(self,kind):
        if self.s.track_locked(self.c.track_id):
            return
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
        if self.s.track_locked(self.c.track_id):
            self.refresh()
            return
        for x in layers:
            if x is item or (item.get("group") and x.get("group")==item["group"]):
                x["hidden"]=node.checkState()==Qt.CheckState.Unchecked
        self.s.commit()
        self.refresh(layers.index(item))

    def group(self):
        ids=self.indices()
        if len(ids)<2 or self.blocked(ids):
            return
        layers=self.c.graphic_layers
        group=None if layers[ids[0]].get("group") and len({layers[i].get("group") for i in ids})==1 else new_id()
        nested = any(layers[j].get("group") for j in ids)
        for i in ids:
            layer = layers[i]
            if group:
                if nested:
                    layer.setdefault("parents", []).append(layer.get("group"))
                layer["group"] = group
            else:
                layer["group"] = layer["parents"].pop() if layer.get("parents") else None
        self.s.commit()
        self.refresh(ids[0])

    def move(self,d):
        ids=self.indices()
        layers=self.c.graphic_layers
        if not ids or self.blocked(ids) or ids[0]+d<0 or ids[-1]+d>=len(layers):
            return
        for i in (reversed(ids) if d>0 else ids):
            layers[i],layers[i+d]=layers[i+d],layers[i]
        self.s.commit()
        self.refresh(ids[0]+d)

    def remove(self):
        ids=self.indices()
        if not ids or self.blocked(ids):
            return
        for i in ids:
            item = self.c.graphic_layers[i]
            if not item.get("base"):
                prefix = f"layer:{item['id']}:"
                for key in [k for k in self.c.keyframes if k.startswith(prefix)]:
                    del self.c.keyframes[key]
        items=[x for i,x in enumerate(self.c.graphic_layers) if i not in ids or x.get("base")]
        self.c.graphic_layers=items
        self.s.commit()
        self.refresh()

    def edit(self):
        i=len(self.c.graphic_layers)-1-self.list.currentRow()
        if not 0<=i<len(self.c.graphic_layers) or self.blocked(self.indices()):
            return
        layer=self.c.graphic_layers[i]
        dlg=QDialog(self)
        dlg.setWindowTitle("Layer Properties")
        form=QFormLayout(dlg)
        controls={}
        transforms = {}
        playhead = self.s.playhead
        style=dict(layer.get("style",{}))
        def numeric(key,title,default,lo,hi,unit=1):
            b=QDoubleSpinBox()
            b.setRange(lo,hi)
            if key in ("x", "y", "scale", "opacity", "rotation"):
                attr = f"layer:{layer['id']}:{key}"
                b.setValue(self.c.value(attr, playhead)*unit)
                mark = QCheckBox("Keyframe")
                mark.setChecked(self.c.animated(attr))
                line = QHBoxLayout()
                line.addWidget(b)
                line.addWidget(mark)
                form.addRow(title, line)
                transforms[key] = (b, mark, unit, b.value())
                return
            b.setValue(style.get(key, default)*unit)
            controls[key]=lambda:b.value()/unit
            form.addRow(title,b)
        numeric("x","X offset (%)",0,-100,100,100)
        numeric("y","Y offset (%)",0,-100,100,100)
        numeric("scale","Scale (%)",1,1,1000,100)
        numeric("rotation","Rotation (°)",0,-3600,3600)
        numeric("opacity","Opacity (%)",1,0,100,100)
        pin = QComboBox()
        pin.addItems(["Center", "Left", "Right", "Top", "Bottom"])
        pin.setCurrentText(layer.get("pin", "Center"))
        form.addRow("Pin to Frame", pin)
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
            if pin.currentText() != layer.get("pin", "Center"):
                layer["pin"] = pin.currentText()
                layer["aspect"] = self.s.project.width / self.s.project.height
            for k, (box, mark, unit, initial) in transforms.items():
                attr = f"layer:{layer['id']}:{k}"
                if not mark.isChecked():
                    if self.c.animated(attr):
                        self.c.toggle_animation(attr, playhead)
                elif not self.c.animated(attr):
                    self.c.toggle_animation(attr, playhead)
                if box.value() != initial:
                    self.c.set_value(attr, playhead, box.value()/unit)
            if not layer.get("base"):
                style.update({k:fn() for k,fn in controls.items()})
                layer["style"]=style
            self.s.commit()
            self.refresh(i)
