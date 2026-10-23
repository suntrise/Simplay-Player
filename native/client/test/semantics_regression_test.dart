// Copyright 2014 The Flutter Authors. All rights reserved.
// Use of this source code is governed by a BSD-style license that can be
// found in the LICENSE file.

import 'dart:ui' as ui;

import 'package:flutter/foundation.dart';
import 'package:flutter/semantics.dart';
import 'package:flutter/widgets.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:flutter/material.dart';
import '../lib/stable_semantics.dart';

typedef SemanticsNodeUpdateObservation = ({
  String label,
  List<StringAttribute>? labelAttributes,
  String value,
  List<StringAttribute>? valueAttributes,
  String hint,
  List<StringAttribute>? hintAttributes,
  Int32List childrenInTraversalOrder,
  Int32List childrenInHitTestOrder,
  Float64List transform,
});

// Adapted from Flutter PR #193372 (BSD-3-Clause), source commit
// b304cf18b6864d141cf08e26a07898901cddb4b5. Checks every serialized node is
// connected in both traversal and hit-test trees, including fade transitions.
void seedNode(ui.SemanticsUpdateBuilder builder, int id, List<int> children) {
  builder.updateNode(
    id: id,
    flags: ui.SemanticsFlags(),
    actions: 0,
    maxValueLength: -1,
    currentValueLength: -1,
    textSelectionBase: -1,
    textSelectionExtent: -1,
    platformViewId: -1,
    scrollChildren: 0,
    scrollIndex: 0,
    traversalParent: -1,
    scrollPosition: 0,
    scrollExtentMax: 0,
    scrollExtentMin: 0,
    rect: const Rect.fromLTWH(0, 0, 100, 100),
    identifier: '',
    label: 'node $id',
    labelAttributes: const [],
    value: '',
    valueAttributes: const [],
    increasedValue: '',
    increasedValueAttributes: const [],
    decreasedValue: '',
    decreasedValueAttributes: const [],
    hint: '',
    hintAttributes: const [],
    tooltip: '',
    textDirection: TextDirection.ltr,
    transform: Float64List.fromList([
      1,
      0,
      0,
      0,
      0,
      1,
      0,
      0,
      0,
      0,
      1,
      0,
      0,
      0,
      0,
      1,
    ]),
    hitTestTransform: Float64List.fromList([
      1,
      0,
      0,
      0,
      0,
      1,
      0,
      0,
      0,
      0,
      1,
      0,
      0,
      0,
      0,
      1,
    ]),
    childrenInTraversalOrder: Int32List.fromList(children),
    childrenInHitTestOrder: Int32List.fromList(children.reversed.toList()),
    additionalActions: Int32List(0),
    headingLevel: 0,
    linkUrl: '',
    role: SemanticsRole.none,
    controlsNodes: null,
    validationResult: SemanticsValidationResult.none,
    hitTestBehavior: ui.SemanticsHitTestBehavior.defer,
    inputType: ui.SemanticsInputType.none,
    locale: null,
    minValue: '',
    maxValue: '',
  );
}

void main() {
  SemanticsUpdateTestBinding();
  test(
    'snapshots reject cycles, root references, duplicates and orphan nodes',
    () {
      final snapshots = SemanticsSnapshots(
        targetFactory: SemanticsUpdateBuilderSpy.new,
      );
      SemanticsUpdateBuilderSpy.observations.clear();
      var builder = snapshots.builder();
      seedNode(builder, 0, [1]);
      seedNode(builder, 1, [0, 2, 2, 77]);
      seedNode(builder, 2, []);
      seedNode(builder, 9, []);
      builder.build().dispose();
      expect(SemanticsUpdateBuilderSpy.observations.keys.toSet(), {0, 1, 2});
      expect(
        SemanticsUpdateBuilderSpy.observations[1]!.childrenInTraversalOrder,
        [2],
      );
      expect(
        SemanticsUpdateBuilderSpy.observations[1]!.childrenInHitTestOrder,
        [2],
      );
      SemanticsUpdateBuilderSpy.observations.clear();
      builder = snapshots.builder();
      seedNode(builder, 2, []);
      builder.build().dispose();
      expect(SemanticsUpdateBuilderSpy.observations.keys.toSet(), {0, 1, 2});
      SemanticsUpdateBuilderSpy.observations.clear();
    },
  );

  testWidgets(
    'Semantics update does not serialize orphan nodes when pushing and popping a route with OverlayPortal',
    (WidgetTester tester) async {
      final SemanticsHandle handle = tester.ensureSemantics();
      await tester.pumpWidget(const Placeholder(), phase: EnginePhase.build);
      SemanticsUpdateBuilderSpy.observations.clear();

      final activeTree = <int, SemanticsNodeUpdateObservation>{};

      void verifyAndCommitUpdate() {
        if (SemanticsUpdateBuilderSpy.observations.isEmpty) {
          return;
        }
        activeTree.addAll(SemanticsUpdateBuilderSpy.observations);

        final reachableInTraversal = <int>{};
        void walkTraversal(int id) {
          expect(
            activeTree.containsKey(id),
            isTrue,
            reason:
                'Node $id referenced in childrenInTraversalOrder was never sent in an update',
          );
          if (!reachableInTraversal.add(id)) {
            return;
          }
          activeTree[id]!.childrenInTraversalOrder.forEach(walkTraversal);
        }

        final reachableInHitTest = <int>{};
        void walkHitTest(int id) {
          expect(
            activeTree.containsKey(id),
            isTrue,
            reason:
                'Node $id referenced in childrenInHitTestOrder was never sent in an update',
          );
          if (!reachableInHitTest.add(id)) {
            return;
          }
          activeTree[id]!.childrenInHitTestOrder.forEach(walkHitTest);
        }

        walkTraversal(0);
        walkHitTest(0);

        for (final int updatedId
            in SemanticsUpdateBuilderSpy.observations.keys) {
          expect(
            reachableInTraversal,
            contains(updatedId),
            reason: 'Updated node $updatedId is an orphan in traversal order',
          );
          expect(
            reachableInHitTest,
            contains(updatedId),
            reason: 'Updated node $updatedId is an orphan in hit-test order',
          );
        }
        expect(reachableInTraversal, equals(reachableInHitTest));

        activeTree.removeWhere(
          (int id, _) => !reachableInTraversal.contains(id),
        );
        SemanticsUpdateBuilderSpy.observations.clear();
      }

      final navigatorKey = GlobalKey<NavigatorState>();
      final portalController = OverlayPortalController()..show();

      await tester.pumpWidget(
        WidgetsApp(
          navigatorKey: navigatorKey,
          color: const Color(0xFF000000),
          onGenerateRoute: (RouteSettings settings) {
            return PageRouteBuilder<void>(
              pageBuilder:
                  (
                    BuildContext context,
                    Animation<double> animation,
                    Animation<double> secondaryAnimation,
                  ) {
                    return Semantics(
                      container: true,
                      label: 'home',
                      excludeSemantics: true,
                      child: SizedBox(width: 100, height: 50),
                    );
                  },
            );
          },
        ),
      );
      verifyAndCommitUpdate();

      // Push a route whose transition starts at opacity 0.0 (like MaterialPageRoute / showDialog)
      // and contains an active OverlayPortal (like Material Slider).
      navigatorKey.currentState!.push(
        PageRouteBuilder<void>(
          pageBuilder:
              (
                BuildContext context,
                Animation<double> animation,
                Animation<double> secondaryAnimation,
              ) {
                return FadeTransition(
                  opacity: animation,
                  child: OverlayPortal(
                    controller: portalController,
                    overlayChildBuilder: (BuildContext context) =>
                        const SizedBox.shrink(),
                    child: Semantics(
                      container: true,
                      label: 'pushed slider',
                      excludeSemantics: true,
                      child: SizedBox(width: 100, height: 50),
                    ),
                  ),
                );
              },
        ),
      );

      // Step through every frame of the push transition.
      for (var i = 0; i < 10; i++) {
        await tester.pump(const Duration(milliseconds: 50));
        verifyAndCommitUpdate();
      }
      expect(
        activeTree.values.any(
          (SemanticsNodeUpdateObservation obs) => obs.label == 'pushed slider',
        ),
        isTrue,
      );

      // Pop the route and step through every frame of the reverse transition.
      navigatorKey.currentState!.pop();
      for (var i = 0; i < 10; i++) {
        await tester.pump(const Duration(milliseconds: 50));
        verifyAndCommitUpdate();
      }

      for (var pass = 0; pass < 4; pass++) {
        navigatorKey.currentState!.push(
          PageRouteBuilder<void>(
            pageBuilder: (context, animation, secondaryAnimation) =>
                FadeTransition(
                  opacity: animation,
                  child: Material(
                    child: Center(
                      child: Overlay.wrap(
                        alwaysSizeToContent: true,
                        clipBehavior: Clip.none,
                        child: Slider(
                          value: 0.5,
                          label: '50',
                          divisions: 100,
                          onChanged: (_) {},
                        ),
                      ),
                    ),
                  ),
                ),
          ),
        );
        for (var frame = 0; frame < 12; frame++) {
          await tester.pump(const Duration(milliseconds: 25));
          verifyAndCommitUpdate();
        }
        navigatorKey.currentState!.pop();
        for (var frame = 0; frame < 12; frame++) {
          await tester.pump(const Duration(milliseconds: 25));
          verifyAndCommitUpdate();
        }
      }
      handle.dispose();
    },
    skip:
        kIsWeb, // [intended] the web engine handles the traversal order itself.
  );
}

class SemanticsUpdateTestBinding extends AutomatedTestWidgetsFlutterBinding {
  final snapshots = SemanticsSnapshots(
    targetFactory: SemanticsUpdateBuilderSpy.new,
  );
  @override
  ui.SemanticsUpdateBuilder createSemanticsUpdateBuilder() {
    return snapshots.builder();
  }
}

class SemanticsUpdateBuilderSpy extends Fake
    implements ui.SemanticsUpdateBuilder {
  final SemanticsUpdateBuilder _builder = ui.SemanticsUpdateBuilder();

  static Map<int, SemanticsNodeUpdateObservation> observations =
      <int, SemanticsNodeUpdateObservation>{};

  @override
  void updateNode({
    required int id,
    required SemanticsFlags flags,
    required int actions,
    required int maxValueLength,
    required int currentValueLength,
    required int textSelectionBase,
    required int textSelectionExtent,
    required int platformViewId,
    required int scrollChildren,
    required int scrollIndex,
    required int? traversalParent,
    required double scrollPosition,
    required double scrollExtentMax,
    required double scrollExtentMin,
    required Rect rect,
    required String identifier,
    required String label,
    List<StringAttribute>? labelAttributes,
    required String value,
    List<StringAttribute>? valueAttributes,
    required String increasedValue,
    List<StringAttribute>? increasedValueAttributes,
    required String decreasedValue,
    List<StringAttribute>? decreasedValueAttributes,
    required String hint,
    List<StringAttribute>? hintAttributes,
    String? tooltip,
    TextDirection? textDirection,
    required Float64List transform,
    required Float64List hitTestTransform,
    required Int32List childrenInTraversalOrder,
    required Int32List childrenInHitTestOrder,
    required Int32List additionalActions,
    int headingLevel = 0,
    String? linkUrl,
    SemanticsRole role = SemanticsRole.none,
    required List<String>? controlsNodes,
    SemanticsValidationResult validationResult = SemanticsValidationResult.none,
    ui.SemanticsHitTestBehavior hitTestBehavior =
        ui.SemanticsHitTestBehavior.defer,
    required ui.SemanticsInputType inputType,
    required ui.Locale? locale,
    required String minValue,
    required String maxValue,
  }) {
    // Makes sure we don't send the same id twice.
    assert(!observations.containsKey(id));
    observations[id] = (
      label: label,
      labelAttributes: labelAttributes,
      hint: hint,
      hintAttributes: hintAttributes,
      value: value,
      valueAttributes: valueAttributes,
      childrenInTraversalOrder: childrenInTraversalOrder,
      childrenInHitTestOrder: childrenInHitTestOrder,
      transform: transform,
    );
  }

  @override
  void updateCustomAction({
    required int id,
    String? label,
    String? hint,
    int overrideId = -1,
  }) => _builder.updateCustomAction(
    id: id,
    label: label,
    hint: hint,
    overrideId: overrideId,
  );

  @override
  ui.SemanticsUpdate build() => _builder.build();
}
