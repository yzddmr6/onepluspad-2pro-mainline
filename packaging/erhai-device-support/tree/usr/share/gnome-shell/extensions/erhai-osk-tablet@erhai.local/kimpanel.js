// SPDX-License-Identifier: GPL-2.0-or-later
//
// Input-method candidates on the on-screen keyboard's suggestion row.
//
// Fcitx5 draws its own candidate window, which the on-screen keyboard can
// neither show nor reach with a finger. Fcitx5 also speaks the kimpanel
// protocol (fcitx5 5.1.19, src/ui/kimpanel/kimpanel.cpp):
//  - it watches the bus name org.kde.impanel and makes the kimpanel user
//    interface available while that name has an owner (113-118); the
//    user-interface manager then prefers it over the classic window;
//  - it hands the candidates to the owner with the method
//    org.kde.impanel2.SetLookupTable(as labels, as texts, as attrs,
//    b hasPrev, b hasNext, i cursor, i layout) on /org/kde/impanel (332);
//  - it reports the pinyin being composed with the signals UpdatePreeditText,
//    ShowPreedit, UpdateAux and ShowAux of org.kde.kimpanel.inputmethod on
//    /kimpanel (292-330);
//  - it listens for the signals SelectCandidate(i), LookupTablePageUp and
//    LookupTablePageDown of org.kde.impanel from the name owner (41-53,
//    519-560). The index counts the entries of SetLookupTable's texts.
//
// The name is owned only while the on-screen keyboard is visible
// (KeyboardManager 'visibility-changed', js/ui/keyboard.js:1107), so with
// the keyboard hidden Fcitx5 keeps its own window for the hardware keyboard.
// The words go into the stock word-suggestion row (Suggestions,
// keyboard.js:121), whose add() acts on press and stops the event.
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import St from 'gi://St';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';

const PANEL_NAME = 'org.kde.impanel';
const PANEL_PATH = '/org/kde/impanel';
const IM_INTERFACE = 'org.kde.kimpanel.inputmethod';
const IM_PATH = '/kimpanel';

const PANEL_XML = `<node>
  <interface name="org.kde.impanel">
    <signal name="SelectCandidate"><arg type="i"/></signal>
    <signal name="LookupTablePageUp"/>
    <signal name="LookupTablePageDown"/>
  </interface>
</node>`;

// Only the methods kimpanel.cpp calls. Without SetRelativeSpotRect in the
// introspection data Fcitx5 uses SetSpotRect (186-222).
const PANEL2_XML = `<node>
  <interface name="org.kde.impanel2">
    <method name="SetSpotRect">
      <arg type="i" direction="in"/><arg type="i" direction="in"/>
      <arg type="i" direction="in"/><arg type="i" direction="in"/>
    </method>
    <method name="SetLookupTable">
      <arg type="as" direction="in"/><arg type="as" direction="in"/>
      <arg type="as" direction="in"/><arg type="b" direction="in"/>
      <arg type="b" direction="in"/><arg type="i" direction="in"/>
      <arg type="i" direction="in"/>
    </method>
  </interface>
</node>`;

export class CandidatePanel {
    constructor() {
        this._texts = [];
        this._hasPrev = false;
        this._hasNext = false;
        this._preedit = '';
        this._showPreedit = false;
        this._aux = '';
        this._showAux = false;
        this._ownerId = 0;

        this._panel = Gio.DBusExportedObject.wrapJSObject(PANEL_XML, {});
        this._panel2 = Gio.DBusExportedObject.wrapJSObject(PANEL2_XML, {
            SetSpotRect: () => {},
            SetLookupTable: (labels, texts, attrs, hasPrev, hasNext) => {
                this._texts = texts;
                this._hasPrev = hasPrev;
                this._hasNext = hasNext;
                this._render();
            },
        });
        this._panel.export(Gio.DBus.session, PANEL_PATH);
        this._panel2.export(Gio.DBus.session, PANEL_PATH);

        this._signalId = Gio.DBus.session.signal_subscribe(null, IM_INTERFACE, null,
            IM_PATH, null, Gio.DBusSignalFlags.NONE,
            (connection, sender, path, iface, signal, params) =>
                this._onImSignal(signal, params.deepUnpack()));

        Main.keyboard.connectObject('visibility-changed', () => this._sync(), this);
        this._sync();
    }

    destroy() {
        Main.keyboard.disconnectObject(this);
        Gio.DBus.session.signal_unsubscribe(this._signalId);
        this._release();
        this._panel.unexport();
        this._panel2.unexport();
        this._texts = [];
        this._render();
    }

    _sync() {
        if (Main.keyboard.visible)
            this._own();
        else
            this._release();
    }

    _own() {
        if (this._ownerId)
            return;
        this._ownerId = Gio.bus_own_name_on_connection(Gio.DBus.session, PANEL_NAME,
            Gio.BusNameOwnerFlags.NONE, null, null);
    }

    _release() {
        if (!this._ownerId)
            return;
        Gio.bus_unown_name(this._ownerId);
        this._ownerId = 0;
    }

    _onImSignal(signal, args) {
        switch (signal) {
        case 'UpdatePreeditText':
            [this._preedit] = args;
            break;
        case 'ShowPreedit':
            [this._showPreedit] = args;
            break;
        case 'UpdateAux':
            [this._aux] = args;
            break;
        case 'ShowAux':
            [this._showAux] = args;
            break;
        case 'ShowLookupTable':
            if (args[0])
                return;
            this._texts = [];
            break;
        default:
            return;
        }
        this._render();
    }

    _emit(name, params = null) {
        this._panel.emit_signal(name, params);
    }

    _render() {
        const suggestions = Main.keyboard._keyboard?._suggestions;
        if (!suggestions)
            return;
        suggestions.clear();
        const composing = [this._showAux ? this._aux : '', this._showPreedit ? this._preedit : '']
            .filter(text => text).join(' ');
        if (this._texts.length === 0)
            return;
        if (composing)
            suggestions.add_child(new St.Label({text: composing, style_class: 'erhai-osk-composing'}));
        if (this._hasPrev)
            suggestions.add('‹', () => this._emit('LookupTablePageUp'));
        this._texts.forEach((text, index) => {
            suggestions.add(text, () =>
                this._emit('SelectCandidate', new GLib.Variant('(i)', [index])));
        });
        if (this._hasNext)
            suggestions.add('›', () => this._emit('LookupTablePageDown'));
    }
}
