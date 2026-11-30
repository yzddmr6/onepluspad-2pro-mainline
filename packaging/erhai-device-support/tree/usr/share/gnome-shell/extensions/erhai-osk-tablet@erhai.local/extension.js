// SPDX-License-Identifier: GPL-2.0-or-later
//
// Tablet behaviour for the GNOME Shell 50 on-screen keyboard. Line numbers
// refer to js/ui/keyboard.js of gnome-shell 50.1.
//
// Width: Keyboard._setActiveLevel() (1688) hands the key grid's column:row
// ratio to an AspectContainer, whose vfunc_allocate() (64) narrows the box to
// that ratio and centres it. The height is fixed by Keyboard._relayout()
// (1624) to a third of a landscape monitor, so on a 3392x2400 panel the keys
// take only the middle of the screen. The grid is homogeneous and expands
// (KeyContainer, 81), so a ratio no box can reach leaves the allocation
// untouched and the keys widen to the full keyboard.
//
// Held keys: a key with a keyval (the arrows of the stock layouts) sends
// press and release together when the finger lifts (Key._release, 312), so
// holding it does nothing. Here the press goes out on touch-down and the
// release on lift through the same virtual keyboard; key repeat then comes
// from the normal keyboard repeat of the client, with no timer here.
//
// Modifiers: _setActiveLevel() calls _disableAllModifiers() (1684) on every
// level change, so tapping Shift after a latched Ctrl drops the Ctrl. The
// latched modifiers are kept across level changes within one layout.
//
// Editing row: Esc, Tab, select all, cut, copy, paste and a history of
// recent clipboard text that can be cleared together with the clipboard
// itself. In terminals, where Ctrl+C interrupts the running
// program, copy and paste use Ctrl+Shift+C/V. The history is collected from
// Meta.Selection owner changes, held in memory only (at most HISTORY_SIZE
// entries) and dropped when the extension is disabled; the extension does
// not run on the lock screen.
import Clutter from 'gi://Clutter';
import Meta from 'gi://Meta';
import St from 'gi://St';

import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';
import {Keyboard} from 'resource:///org/gnome/shell/ui/keyboard.js';

// Larger than any real width:height, so AspectContainer never narrows the box.
const FILL_RATIO = 1e6;
const HISTORY_SIZE = 10;
const LABEL_CHARS = 40;

// Window classes / application IDs whose copy and paste are Ctrl+Shift+C/V.
const TERMINALS = new Set([
    'org.gnome.terminal', 'gnome-terminal-server', 'org.gnome.ptyxis', 'ptyxis',
    'org.gnome.console', 'kgx', 'kitty', 'alacritty', 'foot', 'footclient',
    'com.mitchellh.ghostty', 'org.wezfurlong.wezterm', 'xterm', 'konsole',
    'org.kde.konsole', 'tilix', 'com.gexperts.tilix', 'terminator',
]);

const EDIT_KEYS = [
    {label: 'Esc', keyval: Clutter.KEY_Escape},
    {label: 'Tab', keyval: Clutter.KEY_Tab},
    {label: 'Select all', ctrl: Clutter.KEY_a},
    {label: 'Cut', ctrl: Clutter.KEY_x, terminal: Clutter.KEY_C},
    {label: 'Copy', ctrl: Clutter.KEY_c, terminal: Clutter.KEY_C},
    {label: 'Paste', ctrl: Clutter.KEY_v, terminal: Clutter.KEY_V},
    {label: 'Clipboard', history: true},
];

function controller() {
    return Main.keyboard._keyboard?._keyboardController ?? null;
}

function focusIsTerminal() {
    const window = global.display.focus_window;
    if (!window)
        return false;
    return [window.get_wm_class(), window.get_wm_class_instance(), window.get_sandboxed_app_id()]
        .some(name => name && TERMINALS.has(name.toLowerCase()));
}

// Same outside-touch handling as the shell's LanguageSelectionPopup (158):
// the keyboard is not a modal, so the menu closes itself.
class HistoryPopup extends PopupMenu.PopupMenu {
    constructor(sourceActor) {
        super(sourceActor, 0.5, St.Side.BOTTOM);
        sourceActor.connectObject('notify::mapped', () => {
            if (!sourceActor.is_mapped())
                this.close(true);
        }, this);
    }

    _onCapturedEvent(actor, event) {
        const target = global.stage.get_event_actor(event);
        if (target && (target === this.actor || this.actor.contains(target)))
            return Clutter.EVENT_PROPAGATE;
        const type = event.type();
        if (type === Clutter.EventType.BUTTON_RELEASE || type === Clutter.EventType.TOUCH_END)
            this.close(true);
        return Clutter.EVENT_STOP;
    }

    open(animate) {
        super.open(animate);
        global.stage.connectObject('captured-event', this._onCapturedEvent.bind(this), this);
    }

    close(animate) {
        super.close(animate);
        global.stage.disconnectObject(this);
    }

    destroy() {
        global.stage.disconnectObject(this);
        this.sourceActor.disconnectObject(this);
        super.destroy();
    }
}

export default class OskTabletExtension extends Extension {
    enable() {
        this._history = [];
        this._popup = null;
        this._keyClass = null;
        this._keyOriginal = null;
        this._original = {
            setActiveLevel: Keyboard.prototype._setActiveLevel,
            relayout: Keyboard.prototype._relayout,
        };
        const self = this;
        Keyboard.prototype._setActiveLevel = function (...args) {
            const kept = this._modifiers ? [...this._modifiers] : [];
            const sameLayout = this._currentPage != null && this._layers != null &&
                Object.values(this._layers).includes(this._currentPage);
            self._original.setActiveLevel.apply(this, args);
            if (sameLayout) {
                for (const keyval of kept)
                    this._setModifierEnabled(keyval, true);
            }
            self._fill(this);
            self._patchKeys(this);
        };
        Keyboard.prototype._relayout = function (...args) {
            self._original.relayout.apply(this, args);
            self._attach(this);
        };

        global.display.get_selection().connectObject('owner-changed',
            (selection, type) => {
                if (type === Meta.SelectionType.SELECTION_CLIPBOARD)
                    this._recordClipboard();
            }, this);

        const keyboard = Main.keyboard._keyboard;
        if (keyboard) {
            this._attach(keyboard);
            this._fill(keyboard);
            this._patchKeys(keyboard);
        }
    }

    disable() {
        Keyboard.prototype._setActiveLevel = this._original.setActiveLevel;
        Keyboard.prototype._relayout = this._original.relayout;
        this._original = null;
        if (this._keyClass) {
            Object.assign(this._keyClass.prototype, this._keyOriginal);
            this._keyClass = null;
            this._keyOriginal = null;
        }
        global.display.get_selection().disconnectObject(this);
        this._popup?.destroy();
        this._popup = null;
        this._history = null;

        const keyboard = Main.keyboard._keyboard;
        if (keyboard) {
            keyboard._erhaiEditBar?.destroy();
            delete keyboard._erhaiEditBar;
            if (keyboard._currentPage)
                keyboard._aspectContainer.setRatio(...keyboard._currentPage.getRatio());
        }
    }

    _fill(keyboard) {
        const container = keyboard._aspectContainer;
        if (!container)
            return;
        container._ratio = FILL_RATIO;
        container.queue_relayout();
    }

    // Key is not exported; take its class from a key of the current layout.
    _patchKeys(keyboard) {
        if (this._keyClass || !keyboard._layers)
            return;
        let key = null;
        for (const page of Object.values(keyboard._layers)) {
            key = page.get_children().find(child => child.keyButton && '_keyval' in child);
            if (key)
                break;
        }
        if (!key)
            return;
        const proto = key.constructor.prototype;
        this._keyClass = key.constructor;
        this._keyOriginal = {_press: proto._press, _release: proto._release, cancel: proto.cancel};
        const original = this._keyOriginal;
        proto._press = function (button, ...rest) {
            const device = controller();
            if (device && button === this.keyButton && this._keyval && !this._hasAction &&
                this._extendedKeys.length === 0) {
                device.keyvalPress(this._keyval);
                this._erhaiHeld = device;
            }
            return original._press.call(this, button, ...rest);
        };
        proto._release = function (...args) {
            if (this._erhaiHeld) {
                this._erhaiHeld.keyvalRelease(this._keyval);
                this._erhaiHeld = null;
                // The press already went out; skip the press+release pair.
                this._pressed = false;
            }
            return original._release.apply(this, args);
        };
        proto.cancel = function (...args) {
            if (this._erhaiHeld) {
                this._erhaiHeld.keyvalRelease(this._keyval);
                this._erhaiHeld = null;
            }
            return original.cancel.apply(this, args);
        };
    }

    _attach(keyboard) {
        if (keyboard._erhaiEditBar || !keyboard._aspectContainer)
            return;
        const bar = new St.BoxLayout({style_class: 'erhai-osk-edit-bar', x_expand: true});
        for (const spec of EDIT_KEYS) {
            const button = new St.Button({
                label: spec.label,
                style_class: 'keyboard-key erhai-osk-edit-key',
                can_focus: false,
                x_expand: true,
            });
            const activate = () => this._activate(spec, button);
            // Press handling as in the shell's Suggestions (134): act on
            // press and stop the event so no focus moves.
            button.connect('button-press-event', () => {
                activate();
                return Clutter.EVENT_STOP;
            });
            button.connect('touch-event', (actor, event) => {
                if (event.type() !== Clutter.EventType.TOUCH_BEGIN)
                    return Clutter.EVENT_PROPAGATE;
                activate();
                return Clutter.EVENT_STOP;
            });
            bar.add_child(button);
        }
        keyboard.insert_child_below(bar, keyboard._aspectContainer);
        keyboard._erhaiEditBar = bar;
    }

    _activate(spec, button) {
        const device = controller();
        if (!device)
            return;
        if (spec.history) {
            this._showHistory(button);
        } else if (spec.ctrl) {
            if (spec.terminal && focusIsTerminal())
                this._sendCombo(device, [Clutter.KEY_Control_L, Clutter.KEY_Shift_L], spec.terminal);
            else
                this._sendCombo(device, [Clutter.KEY_Control_L], spec.ctrl);
        } else {
            device.keyvalPress(spec.keyval);
            device.keyvalRelease(spec.keyval);
        }
    }

    _sendCombo(device, modifiers, keyval) {
        for (const modifier of modifiers)
            device.keyvalPress(modifier);
        device.keyvalPress(keyval);
        device.keyvalRelease(keyval);
        for (const modifier of [...modifiers].reverse())
            device.keyvalRelease(modifier);
    }

    _paste() {
        const device = controller();
        if (!device)
            return;
        if (focusIsTerminal())
            this._sendCombo(device, [Clutter.KEY_Control_L, Clutter.KEY_Shift_L], Clutter.KEY_V);
        else
            this._sendCombo(device, [Clutter.KEY_Control_L], Clutter.KEY_v);
    }

    _recordClipboard() {
        St.Clipboard.get_default().get_text(St.ClipboardType.CLIPBOARD, (clipboard, text) => {
            if (!this._history || !text)
                return;
            this._history = [text, ...this._history.filter(t => t !== text)].slice(0, HISTORY_SIZE);
        });
    }

    _showHistory(button) {
        this._popup?.destroy();
        this._popup = new HistoryPopup(button);
        if (this._history.length === 0) {
            const item = this._popup.addAction('No copied text yet', () => {});
            item.can_focus = false;
            item.setSensitive(false);
        }
        for (const text of this._history) {
            const oneLine = text.replace(/\s+/g, ' ').trim();
            const label = oneLine.length > LABEL_CHARS
                ? `${oneLine.slice(0, LABEL_CHARS)}…` : oneLine;
            const item = this._popup.addAction(label || '(blank)', () => {
                // set_text() makes the shell the clipboard owner before it
                // returns, so the paste request that follows reads this text.
                St.Clipboard.get_default().set_text(St.ClipboardType.CLIPBOARD, text);
                this._paste();
            });
            item.can_focus = false;
        }
        if (this._history.length > 0) {
            this._popup.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
            const clear = this._popup.addAction('Clear history and clipboard', () => {
                this._history = [];
                // Replace the current clipboard content too; the owner change
                // this causes records nothing because the text is empty.
                St.Clipboard.get_default().set_text(St.ClipboardType.CLIPBOARD, '');
            });
            clear.can_focus = false;
        }
        Main.layoutManager.addTopChrome(this._popup.actor);
        this._popup.open(true);
    }
}
