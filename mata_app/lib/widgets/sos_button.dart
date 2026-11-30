import 'package:flutter/material.dart';

import '../screens/sos_screen.dart';
import '../theme/mata_theme.dart';

/// The SOS button shown at the top of every page inside the app (PBI-19).
/// Tapping it starts the SOS flow at once.
class SosButton extends StatelessWidget {
  const SosButton({
    this.onTap,
    super.key,
  });

  /// Left out, the button opens the SOS flow (PBI-19).
  final VoidCallback? onTap;

  static const Color red = Color(0xFFB71616);

  @override
  Widget build(BuildContext context) {
    return DecoratedBox(
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(999),
        boxShadow: [
          BoxShadow(
            color: red.withValues(alpha: 0.7),
            blurRadius: 18,
            spreadRadius: -8,
            offset: const Offset(0, 8),
          ),
        ],
      ),
      child: Material(
        color: red,
        shape: const StadiumBorder(),
        child: InkWell(
          onTap: onTap ?? () => openSos(context),
          customBorder: const StadiumBorder(),
          child: SizedBox(
            height: 36,
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 14),
              child: Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  const Icon(
                    Icons.phone_in_talk_outlined,
                    color: Colors.white,
                    size: 17,
                  ),
                  const SizedBox(width: 6),
                  Text(
                    'SOS',
                    style: MataText.body(
                      color: Colors.white,
                      fontSize: 13,
                      fontWeight: FontWeight.w700,
                      height: 1,
                      letterSpacing: 1,
                    ),
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}
