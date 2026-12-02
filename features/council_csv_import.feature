Feature: Permitted staff can import councils from CSV

  Background:
    Given the user "admin2" with the "admin" exists in the backend
    And no login attempt blocks for the user "admin2"
    And the council CSV feature fixtures are clear
    And the user is on the admin login page
    And enter text "admin2" for id "id_username"
    And enter text "admin" for id "id_password"
    And click button with text "Log in"

  Scenario: Preview GLA and its domain without saving any records
    When preview this council CSV:
      """
      Organisation,GSS code,Type,Domains
      CSV Test GLA,E61000001,Council,cs868-gla.gov.uk
      """
    Then the council import reports "1 would be created, 0 would be updated, 0 unchanged."
    And the council CSV preview shows GLA without saving
    And the council CSV upload changed no records

  Scenario: Import GLA as Council and re-import without duplicates or history changes
    When upload this council CSV:
      """
      Organisation,GSS code,Type,Domains
      CSV Test GLA,E61000001,Council,cs868-gla.gov.uk
      """
    Then the council import reports "1 created, 0 updated, 0 unchanged."
    And the GLA CSV record is stored as Council with its own subtype
    And the council CSV upload changed no users or profiles
    When upload this council CSV:
      """
      Organisation,GSS code,Type,Domains
      CSV Test GLA,E61000001,Council,cs868-gla.gov.uk
      """
    Then the council import reports "0 created, 0 updated, 1 unchanged."
    And the council CSV upload changed no records

  Scenario: The London regional code remains invalid for a Council
    When preview this council CSV:
      """
      Organisation,GSS code,Type,Domains
      CSV Test GLA,E12000007,Council,cs868-gla.gov.uk
      """
    Then the council import shows error "E12000007 is not the GSS code"
    And the council CSV upload changed no records

  Scenario: Import councils and combined authorities with shared domains and re-import safely
    When upload this council CSV:
      """
      Organisation,GSS code,Type,Domains
      CSV Test Council,E06000001,Council,cs681-shared.gov.uk
      CSV Test Combined Authority,E47000001,Council,cs681-shared.gov.uk
      """
    Then the council import reports "2 created, 0 updated, 0 unchanged."
    And the council CSV records have the expected subtypes and shared domain
    When upload this council CSV:
      """
      Organisation,GSS code,Type,Domains
      CSV Test Council,E06000001,Council,cs681-shared.gov.uk
      CSV Test Combined Authority,E47000001,Council,cs681-shared.gov.uk
      """
    Then the council import reports "0 created, 0 updated, 2 unchanged."
    And the council CSV upload changed no records
    When upload this council CSV:
      """
      Organisation,GSS code,Type,Domains
      CSV Renamed Council,E06000001,Council,
      CSV Test Combined Authority,E47000001,Council,
      """
    Then the council import reports "0 created, 1 updated, 1 unchanged."
    And the council CSV rename preserves organisation IDs and domain links
    And the council CSV upload changed no users or profiles

  Scenario: An invalid council code prevents every organisation and domain write
    When upload this council CSV:
      """
      Organisation,GSS code,Type,Domains
      CSV Test Council,E06000001,Council,cs681-new.gov.uk
      CSV Test Combined Authority,E08000099,Council,cs681-new.gov.uk
      """
    Then the council import shows error "E08000099 is not the GSS code"
    And the council CSV upload changed no records

  Scenario: The removed contact email column is rejected
    When upload this council CSV:
      """
      Organisation,GSS code,Type,Contact email
      CSV Test Council,E06000001,Council,legacy@example.gov.uk
      """
    Then the council import shows error "Unsupported columns: Contact email."
    And the council CSV upload changed no records

  Scenario: Organisation-add permission alone cannot create allowed domains or links
    Given the council CSV importer has only the permissions "add_organisation"
    When upload this council CSV:
      """
      Organisation,GSS code,Type,Domains
      CSV Test Council,E06000001,Council,cs681-new.gov.uk
      CSV Test Combined Authority,E47000001,Council,
      """
    Then the council import shows error "Missing required permission: webcaf.add_allowedemaildomain."
    And the council import shows error "Missing required permission: webcaf.add_organisationemaildomain."
    And the council CSV upload changed no records

  Scenario: An open Admin form cannot overwrite an imported council rename
    When upload this council CSV:
      """
      Organisation,GSS code,Type,Domains
      CSV Test Council,E06000001,Council,cs681-shared.gov.uk
      """
    Then the council import reports "1 created, 0 updated, 0 unchanged."
    When the imported council Admin edit page is opened in another tab
    And upload this council CSV:
      """
      Organisation,GSS code,Type,Domains
      CSV Renamed Council,E06000001,Council,
      """
    Then the council import reports "0 created, 1 updated, 0 unchanged."
    When the old council Admin form is saved with name "CSV Test Council"
    Then the stale council Admin save is rejected without changing any records

  Scenario: Staff need the relevant permissions for domain imports and council updates
    Given the council CSV importer has only the permissions "add_organisation,add_allowedemaildomain,add_organisationemaildomain"
    When upload this council CSV:
      """
      Organisation,GSS code,Type,Domains
      CSV Test Council,E06000001,Council,cs681-shared.gov.uk
      CSV Test Combined Authority,E47000001,Council,cs681-shared.gov.uk
      """
    Then the council import reports "2 created, 0 updated, 0 unchanged."
    And the council CSV records have the expected subtypes and shared domain
    And the council CSV upload changed no users or profiles
    When upload this council CSV:
      """
      Organisation,GSS code,Type,Domains
      CSV Test Council,E06000001,Council,cs681-shared.gov.uk
      CSV Test Combined Authority,E47000001,Council,cs681-shared.gov.uk
      """
    Then the council import reports "0 created, 0 updated, 2 unchanged."
    And the council CSV upload changed no records
    When upload this council CSV:
      """
      Organisation,GSS code,Type,Domains
      CSV Renamed Council,E06000001,Council,
      CSV Test Combined Authority,E47000001,Council,
      """
    Then the council import shows error "Missing required permission: webcaf.change_organisation."
    And the council CSV upload changed no records
