import 'location_service.dart';
import '../models/emergency_contact.dart';

/// How a send attempt ended (PBI-20, PBI-21, PBI-24).
enum SosOutcome { sent, failed, noDefaultContact, noNetwork, partial, unknown }

/// Reasons that mean the phone has no line ready to send a text message,
/// as opposed to a send that was tried and failed (PBI-21).
const Set<String> noLineReasons = {
  'unsupported_device',
  'no_default_sim',
  'sim_not_ready',
  'no_sim',
};

/// The result of preparing or sending one SOS alert.
class SosResult {
  const SosResult({
    required this.outcome,
    this.contactName,
    this.locationIncluded = false,
    this.reason,
    this.retryAllowed = false,
  });

  final SosOutcome outcome;
  final String? reason;

  /// True only when the sender knows dispatch never occurred.
  final bool retryAllowed;

  /// The default contact the alert was addressed to, for the result screen.
  final String? contactName;

  /// Whether the message carried a map link (PBI-24, AC 1).
  final bool locationIncluded;

  @override
  String toString() =>
      'SosResult(${outcome.name}, $contactName, location: $locationIncluded)';
}

/// Sends the emergency SMS. [AndroidSmsSender] (android_sms_sender.dart)
/// implements it on the phone (PBI-20, PBI-21).
///
/// The SOS controller calls [send] once when the countdown ends or the user
/// presses "Send now", and again only if the user presses Try Again or, when
/// the phone could not confirm the alert, Send Again. It never calls it after
/// a cancel or an interruption unless the user then presses Send Now.
///
/// [location] has already been fetched within the 5-second limit while the
/// countdown was running, so [send] does not need to wait for a fix. When
/// [LocationResult.isAvailable] is false the message should say that the
/// location is unavailable (PBI-21, AC 2 and 4); [LocationResult.mapLink]
/// gives the link when it is available.
///
/// [send] should not throw. An exception after dispatch is conservatively
/// treated as [SosOutcome.unknown], with no retry offered.
abstract class SosSender {
  /// Checks, without asking for any permission, whether the phone has a
  /// line that can send a text message (PBI-21). Null means it has one; a
  /// result means SOS cannot text anyone from this phone right now.
  Future<SosResult?> checkLine();

  /// Freezes a recipient and resolves permission/SIM without dispatching.
  /// Null means ready; a result means preparation failed.
  Future<SosResult?> prepare(EmergencyContact contact);
  /// Sends the alert to the prepared contact.
  Future<SosResult> send({required LocationResult location});
}

/// Test stand-in that sends nothing, used when the app is run with
/// --dart-define=SOS_TEST_MODE=true (see sos_setup.dart).
class StubSosSender implements SosSender {
  StubSosSender({
    this.outcome = SosOutcome.sent,
    this.contactName = 'Test contact',
    this.delay = const Duration(milliseconds: 800),
  });

  final SosOutcome outcome;
  final String? contactName;
  final Duration delay;

  @override
  Future<SosResult?> checkLine() async => null;

  @override
  Future<SosResult?> prepare(EmergencyContact contact) async => null;

  @override
  Future<SosResult> send({required LocationResult location}) async {
    await Future<void>.delayed(delay);
    return SosResult(
      outcome: outcome,
      contactName: contactName,
      locationIncluded: outcome == SosOutcome.sent && location.isAvailable,
    );
  }
}
