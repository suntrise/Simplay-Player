import 'package:flet/flet.dart';
import 'package:flet_audio/flet_audio.dart' as audio;
import 'package:flutter/material.dart';
import 'stable_semantics.dart';

void main(List<String> args) async {
  StableSemanticsBinding();
  await setupDesktop();
  if (args.isEmpty) throw ArgumentError('Flet socket path is required');
  if (args.length > 1) await File(args[1]).writeAsString('$pid');
  final extensions = [audio.Extension()];
  for (final extension in extensions) {
    extension.ensureInitialized();
  }
  runApp(
    FletApp(
      title: 'Simplay Player',
      pageUrl: args[0],
      assetsDir: args.length > 2 ? args[2] : '',
      extensions: extensions,
    ),
  );
}
