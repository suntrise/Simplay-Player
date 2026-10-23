// Copyright 2026 Simplay contributors. MIT.
// Preserve accessible annotations while avoiding malformed incremental trees in
// the stock desktop AccessibilityBridge. Send a complete rooted snapshot.
import 'dart:typed_data';
import 'dart:ui' as ui;
import 'package:flutter/widgets.dart';

class StableSemanticsBinding extends WidgetsFlutterBinding {
  final snapshots = SemanticsSnapshots();
  @override
  ui.SemanticsUpdateBuilder createSemanticsUpdateBuilder() =>
      snapshots.builder();
}

class SemanticsSnapshots {
  final Map<int, _Node> _nodes = {};
  final ui.SemanticsUpdateBuilder Function() targetFactory;
  SemanticsSnapshots({ui.SemanticsUpdateBuilder Function()? targetFactory})
    : targetFactory = targetFactory ?? ui.SemanticsUpdateBuilder.new;
  ui.SemanticsUpdateBuilder builder() => _SnapshotBuilder(this);
  Set<int> commit(ui.SemanticsUpdateBuilder target) {
    final visited = <int>{};
    final children = <int, List<int>>{};
    void visit(int id) {
      if (!_nodes.containsKey(id) || !visited.add(id)) return;
      children[id] = [];
      for (final child in _nodes[id]!.traversal) {
        if (!_nodes.containsKey(child) || visited.contains(child)) continue;
        children[id]!.add(child);
        visit(child);
      }
    }

    visit(0);
    for (final id in visited) {
      final node = _nodes[id]!;
      final traversal = Int32List.fromList(children[id]!);
      final hit = node.hit.where(children[id]!.contains).toSet().toList();
      for (final child in children[id]!) {
        if (!hit.contains(child)) hit.add(child);
      }
      node.write(target, traversal, Int32List.fromList(hit));
    }
    _nodes.removeWhere((id, node) => !visited.contains(id));
    return visited;
  }
}

class _Node {
  final List<int> traversal;
  final List<int> hit;
  final void Function(ui.SemanticsUpdateBuilder, Int32List, Int32List) write;
  _Node(this.traversal, this.hit, this.write);
}

class _SnapshotBuilder implements ui.SemanticsUpdateBuilder {
  final SemanticsSnapshots owner;
  late final ui.SemanticsUpdateBuilder _target;
  _SnapshotBuilder(this.owner) {
    _target = owner.targetFactory();
  }
  @override
  void updateNode({
    required int id,
    required ui.SemanticsFlags flags,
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
    List<ui.StringAttribute>? labelAttributes,
    required String value,
    List<ui.StringAttribute>? valueAttributes,
    required String increasedValue,
    List<ui.StringAttribute>? increasedValueAttributes,
    required String decreasedValue,
    List<ui.StringAttribute>? decreasedValueAttributes,
    required String hint,
    List<ui.StringAttribute>? hintAttributes,
    String? tooltip,
    TextDirection? textDirection,
    required Float64List transform,
    required Float64List hitTestTransform,
    required Int32List childrenInTraversalOrder,
    required Int32List childrenInHitTestOrder,
    required Int32List additionalActions,
    int headingLevel = 0,
    String? linkUrl,
    ui.SemanticsRole role = ui.SemanticsRole.none,
    required List<String>? controlsNodes,
    ui.SemanticsValidationResult validationResult =
        ui.SemanticsValidationResult.none,
    ui.SemanticsHitTestBehavior hitTestBehavior =
        ui.SemanticsHitTestBehavior.defer,
    required ui.SemanticsInputType inputType,
    required ui.Locale? locale,
    required String minValue,
    required String maxValue,
  }) {
    final safeTransform = Float64List.fromList(transform);
    final safeLabelAttributes = List<ui.StringAttribute>.of(
      labelAttributes ?? const [],
    );
    final safeValueAttributes = List<ui.StringAttribute>.of(
      valueAttributes ?? const [],
    );
    final safeIncreasedAttributes = List<ui.StringAttribute>.of(
      increasedValueAttributes ?? const [],
    );
    final safeDecreasedAttributes = List<ui.StringAttribute>.of(
      decreasedValueAttributes ?? const [],
    );
    final safeHintAttributes = List<ui.StringAttribute>.of(
      hintAttributes ?? const [],
    );
    final safeActions = Int32List.fromList(additionalActions);
    final safeControls = controlsNodes == null
        ? null
        : List<String>.of(controlsNodes);
    owner._nodes[id] = _Node(
      List<int>.of(childrenInTraversalOrder),
      List<int>.of(childrenInHitTestOrder),
      (target, traversal, hit) => target.updateNode(
        id: id,
        flags: flags,
        actions: actions,
        maxValueLength: maxValueLength,
        currentValueLength: currentValueLength,
        textSelectionBase: textSelectionBase,
        textSelectionExtent: textSelectionExtent,
        platformViewId: platformViewId,
        scrollChildren: scrollChildren,
        scrollIndex: scrollIndex,
        traversalParent: -1,
        scrollPosition: scrollPosition,
        scrollExtentMax: scrollExtentMax,
        scrollExtentMin: scrollExtentMin,
        rect: rect,
        identifier: identifier,
        label: label,
        labelAttributes: safeLabelAttributes,
        value: value,
        valueAttributes: safeValueAttributes,
        increasedValue: increasedValue,
        increasedValueAttributes: safeIncreasedAttributes,
        decreasedValue: decreasedValue,
        decreasedValueAttributes: safeDecreasedAttributes,
        hint: hint,
        hintAttributes: safeHintAttributes,
        tooltip: tooltip ?? '',
        textDirection: textDirection,
        transform: safeTransform,
        hitTestTransform: safeTransform,
        childrenInTraversalOrder: traversal,
        childrenInHitTestOrder: hit,
        additionalActions: safeActions,
        headingLevel: headingLevel,
        linkUrl: linkUrl ?? '',
        role: role,
        controlsNodes: safeControls,
        validationResult: validationResult,
        hitTestBehavior: hitTestBehavior,
        inputType: inputType,
        locale: locale,
        minValue: minValue,
        maxValue: maxValue,
      ),
    );
  }

  @override
  void updateCustomAction({
    required int id,
    String? label,
    String? hint,
    int overrideId = -1,
  }) => _target.updateCustomAction(
    id: id,
    label: label,
    hint: hint,
    overrideId: overrideId,
  );
  @override
  ui.SemanticsUpdate build() {
    owner.commit(_target);
    return _target.build();
  }
}
