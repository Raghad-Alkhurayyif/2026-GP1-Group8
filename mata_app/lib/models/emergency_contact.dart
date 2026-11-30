/// One saved emergency contact, stored at
/// users/{uid}/emergencyContacts/{id} in Firestore. The SOS alert goes to the
/// contact marked [isDefault].
class EmergencyContact {
  const EmergencyContact({
    required this.id,
    required this.name,
    required this.phoneNumber,
    required this.isDefault,
  });

  final String id;
  final String name;
  final String phoneNumber;
  final bool isDefault;

  /// Builds a contact from a Firestore document.
  factory EmergencyContact.fromMap(
    String id,
    Map<String, dynamic> data,
  ) {
    return EmergencyContact(
      id: id,
      name: data['name'] as String? ?? '',
      phoneNumber: data['phoneNumber'] as String? ?? '',
      isDefault: data['isDefault'] as bool? ?? false,
    );
  }

  EmergencyContact copyWith({
    String? id,
    String? name,
    String? phoneNumber,
    bool? isDefault,
  }) {
    return EmergencyContact(
      id: id ?? this.id,
      name: name ?? this.name,
      phoneNumber: phoneNumber ?? this.phoneNumber,
      isDefault: isDefault ?? this.isDefault,
    );
  }
}