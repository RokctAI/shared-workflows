// Copyright (c) 2026 ROKCT INTELLIGENCE (PTY) LTD
//
// Permission is hereby granted, free of charge, to any person obtaining a copy
// of this software and associated documentation files (the "Software"), to deal
// in the Software without restriction, including without limitation the rights
// to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
// copies of the Software, and to permit persons to whom the Software is
// furnished to do so, subject to the following conditions:
//
// The above copyright notice and this permission notice shall be included in all
// copies or substantial portions of the Software.
//
// THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
// IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
// FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
// AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
// LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
// OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
// SOFTWARE.

// OPT-IN (templates/tour-app/ in RokctAI/shared-workflows): true vector SVG
// of every tour screen, recorded on the emulator from the same live screen
// the tour photographs. Copy this file and templates/render-harness/
// vector_svg.dart into the app's integration_test/, and call
// `TourVector.record(tester, step.key)` in guided_tour_test.dart right after
// a screenshot step's hold (see README.md, "True vector screens").
//
// Off unless the host sets `debug.tour.vector=1`, which
// universal-guided-tour.yml does only on the Android phone leg of a repo
// that ships integration_test/vector_svg.dart. Each screen is written to
// the app's temp dir as tour_vector/<key>.vector.svg; the workflow pulls
// them with `run-as` (the tour APK is a debug build), cuts the fonts down
// with scripts/render/svg_fonts.py and commits them as
// <output-dir>/svg/<key-with-dashes>.vector.svg.
//
// The SVG is the Flutter frame only: the Android status bar and navigation
// bar are system UI, not part of the app's render tree, so they are not in
// it (the app's own background shows there instead).

import 'dart:convert';
import 'dart:io';

import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';

import 'vector_svg.dart';

class TourVector {
  static bool? _on;
  static bool _fontsReady = false;

  static bool get on => _on ??= _prop('debug.tour.vector') == '1';

  static String _prop(String name) {
    try {
      return (Process.runSync('/system/bin/getprop', <String>[name]).stdout
              as String)
          .trim();
    } catch (_) {
      return '';
    }
  }

  static Directory get _outDir =>
      Directory('${Directory.systemTemp.path}/tour_vector');

  /// Writes the current screen as `<key>.vector.svg`. Never throws: a
  /// failure is logged as TOUR_VECTOR_ERROR and the tour carries on.
  static Future<void> record(WidgetTester tester, String key) async {
    if (!on) return;
    try {
      if (!_fontsReady) {
        await _loadFonts();
        _fontsReady = true;
      }
      final RenderView view = tester.binding.renderViews.first;
      final RenderObject? root = view.child;
      if (root == null) throw StateError('render view has no child');
      final VectorSvgRecorder recorder = VectorSvgRecorder(
        devicePixelRatio: view.flutterView.devicePixelRatio,
      )..paint(root);
      final String svg = await recorder.finish();
      _outDir.createSync(recursive: true);
      // Written whole, then renamed, so the host never copies half a file.
      File('${_outDir.path}/$key.vector.svg.tmp')
        ..writeAsStringSync(svg)
        ..renameSync('${_outDir.path}/$key.vector.svg');
      debugPrint(
        'TOUR_VECTOR:$key:${recorder.vectorTexts} texts,'
        '${recorder.rasterFallbacks} bitmaps',
      );
    } catch (error) {
      final String text = '$error'.split('\n').first;
      debugPrint('TOUR_VECTOR_ERROR:$key:$text');
    }
  }

  /// The app's bundled fonts (FontManifest.json) written out as files so
  /// the recorder can embed them, plus whatever google_fonts cached.
  static Future<void> _loadFonts() async {
    final Directory dir = Directory('${Directory.systemTemp.path}/tour_fonts')
      ..createSync(recursive: true);
    final List<dynamic> manifest =
        json.decode(await rootBundle.loadString('FontManifest.json'))
            as List<dynamic>;
    var n = 0;
    for (final dynamic family in manifest) {
      final String name = (family as Map<String, dynamic>)['family'] as String;
      final List<File> files = <File>[];
      for (final dynamic font in family['fonts'] as List<dynamic>) {
        final String asset = (font as Map<String, dynamic>)['asset'] as String;
        final ByteData data = await rootBundle.load(asset);
        final File file = File('${dir.path}/${n++}_${asset.split('/').last}')
          ..writeAsBytesSync(data.buffer.asUint8List());
        files.add(file);
      }
      VectorSvgFonts.register(name, files);
    }
    // google_fonts keeps downloaded faces in the app support dir
    // (/data/user/0/<pkg>/files), a sibling of the cache dir.
    VectorSvgFonts.scanDirectory(
      Directory('${Directory.systemTemp.parent.path}/files'),
    );
  }
}
