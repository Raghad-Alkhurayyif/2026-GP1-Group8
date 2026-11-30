import 'dart:async';

import 'package:cloud_firestore/cloud_firestore.dart';
import 'package:firebase_auth/firebase_auth.dart';

/// Saves each symptom assessment in Firestore under
/// users/{uid}/symptomSubmissions. A submission is created as 'processing'
/// when the user presses Submit, then marked 'confirmed' with the reviewed
/// symptoms, or 'failed' if the analysis could not finish.
class AssessmentService {
  final FirebaseAuth _auth = FirebaseAuth.instance;
  final FirebaseFirestore _firestore = FirebaseFirestore.instance;

  /// Firestore keeps a write waiting until the server confirms it, so with
  /// no internet the call would never return. After this long we stop
  /// waiting and tell the user, with a TimeoutException.
  static const Duration _timeout = Duration(seconds: 15);

  /// Saves the description as a new 'processing' submission and returns
  /// its id.
  Future<String> createSymptomSubmission({required String description}) async {
    final user = _auth.currentUser;
    final cleanedDescription = description.trim();

    if (user == null) {
      throw FirebaseAuthException(
        code: 'user-not-signed-in',
        message: 'No signed-in user was found.',
      );
    }

    if (cleanedDescription.isEmpty) {
      throw ArgumentError('The symptom description cannot be empty.');
    }

    final submission = _firestore
        .collection('users')
        .doc(user.uid)
        .collection('symptomSubmissions')
        .doc();

    await submission.set({
      'userId': user.uid,
      'description': cleanedDescription,
      'recognizedSymptoms': <Map<String, dynamic>>[],
      'subject': null,
      'subjectAge': null,
      'status': 'processing',
      'createdAt': FieldValue.serverTimestamp(),
      'updatedAt': FieldValue.serverTimestamp(),
    }).timeout(_timeout);

    return submission.id;
  }

  /// Stores the symptoms the user confirmed on the review screen, who the
  /// assessment is for, their age and the follow-up details.
  Future<void> completeSymptomSubmission({
    required String submissionId,
    required List<dynamic> symptoms,
    required List<dynamic> negatedSymptoms,
    required bool isForCurrentUser,
    required int subjectAge,
    required Map<String, Map<String, dynamic>> symptomDetails,
  }) async {
    final user = _auth.currentUser;

    if (user == null) {
      throw FirebaseAuthException(
        code: 'user-not-signed-in',
        message: 'No signed-in user was found.',
      );
    }

    final recognizedSymptoms = [
      ..._prepareSymptoms(symptoms, isAsserted: true),
      ..._prepareSymptoms(negatedSymptoms, isAsserted: false),
    ];

    await _firestore
        .collection('users')
        .doc(user.uid)
        .collection('symptomSubmissions')
        .doc(submissionId)
        .update({
          'recognizedSymptoms': recognizedSymptoms,
          'symptomDetails': symptomDetails,
          'subject': isForCurrentUser ? 'self' : 'other',
          'subjectAge': subjectAge,
          'status': 'confirmed',
          'updatedAt': FieldValue.serverTimestamp(),
        })
        .timeout(_timeout);
  }

  /// Marks a submission whose analysis could not be completed.
  Future<void> failSymptomSubmission({required String submissionId}) async {
    final user = _auth.currentUser;

    if (user == null) {
      throw FirebaseAuthException(
        code: 'user-not-signed-in',
        message: 'No signed-in user was found.',
      );
    }

    await _firestore
        .collection('users')
        .doc(user.uid)
        .collection('symptomSubmissions')
        .doc(submissionId)
        .update({
          'status': 'failed',
          'updatedAt': FieldValue.serverTimestamp(),
        })
        .timeout(_timeout);
  }

  /// Converts the server's symptom entries into the fields saved in
  /// Firestore. [isAsserted] is false for symptoms the user denied.
  List<Map<String, dynamic>> _prepareSymptoms(
    List<dynamic> symptoms, {
    required bool isAsserted,
  }) {
    return symptoms
        .whereType<Map>()
        .map(
          (symptom) => <String, dynamic>{
            'column': symptom['column']?.toString(),
            'isAsserted': isAsserted,
            'matchedText': symptom['matched_text']?.toString(),
            'layer': symptom['layer']?.toString(),
            'display': symptom['display']?.toString(),
            'userConfirmed': symptom['user_confirmed'] == true,
          },
        )
        .where(
          (symptom) =>
              symptom['column'] != null &&
              symptom['column'].toString().trim().isNotEmpty,
        )
        .toList();
  }

  /// The signed-in user's age in whole years, from their date of birth.
  Future<int> getCurrentUserAge() async {
    final user = _auth.currentUser;

    if (user == null) {
      throw FirebaseAuthException(
        code: 'user-not-signed-in',
        message: 'No signed-in user was found.',
      );
    }

    final snapshot = await _firestore
        .collection('users')
        .doc(user.uid)
        .get()
        .timeout(_timeout);

    final dateOfBirth = snapshot.data()?['dateOfBirth'];

    if (dateOfBirth is! Timestamp) {
      throw StateError('The user date of birth was not found.');
    }

    final birthDate = dateOfBirth.toDate();
    final today = DateTime.now();

    var age = today.year - birthDate.year;

    final birthdayHasNotOccurred =
        today.month < birthDate.month ||
        (today.month == birthDate.month && today.day < birthDate.day);

    if (birthdayHasNotOccurred) {
      age--;
    }

    return age;
  }
}
