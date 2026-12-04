Feature: Create and edit a new user for the organisation

  Background:
    Given Organisation "Ministry of Agriculture" of type "ministerial-department" exists with systems "System 1, System 2, System 3"
#    Database does not store the passwords
    And the user "other@example.gov.uk" exists
    And User "other@example.gov.uk" has the profile "GovAssure lead" assigned in "Ministry of Agriculture"
    And the application is running
    And cookies have been "accepted"
    And the user signs in with One Login as "other@example.gov.uk"

  Scenario: GovAssure lead can see option to create users and create an Organisation user and then edit
    Given Think time 1 seconds
    Then they should see page title "GovAssure lead - My account - other - Assess and manage your council's cyber resilience - GOV.UK"
    And check user is logged in against organisation "Ministry of Agriculture"
    And a button with text "Start a self-assessment"
    And link with text "Your organisation details"
    And link with text "Manage users"
    When click link with text "Manage users"
    Then they should see page title "Manage users - other - Assess and manage your council's cyber resilience - GOV.UK"
    And select radio with value "yes"
    And click button with text "Continue"
    Then they should see page title "Manage user - other - Assess and manage your council's cyber resilience - GOV.UK"
    And enter text "The" for id "first_name"
    And enter text "Tester" for id "last_name"
    And enter text "The.Tester@Example.gov.uk" for id "email"
    And select radio with value "organisation_user"
    And click button with text "Save and continue"
    Then they should see page title "Manage user - other - Assess and manage your council's cyber resilience - GOV.UK"
    Then they should see a summary card with header "Ministry of Agriculture" keys "Full name, Email address, User role" and values "The Tester, The.Tester@Example.gov.uk, Organisation user"
    And a button with text "Change"
    And click button with text "Save and continue"
    Then User model with email "the.tester@example.gov.uk" should exist with "organisation_user" user role
    And exactly one user matches email "the.tester@example.gov.uk" ignoring case

  Scenario: GovAssure lead reuses an existing mixed-case account when adding a user
    Given the user "The.Tester@Example.gov.uk" exists
    When click link with text "Manage users"
    And select radio with value "yes"
    And click button with text "Continue"
    And enter text "The" for id "first_name"
    And enter text "Tester" for id "last_name"
    And enter text "the.tester@example.gov.uk" for id "email"
    And select radio with value "organisation_user"
    And click button with text "Save and continue"
    And click button with text "Save and continue"
    Then User model with email "The.Tester@Example.gov.uk" should exist with "organisation_user" user role
    And exactly one user matches email "the.tester@example.gov.uk" ignoring case

  Scenario: Invalid email is rejected even when browser validation is bypassed
    When click link with text "Manage users"
    And select radio with value "yes"
    And click button with text "Continue"
    And enter text "The" for id "first_name"
    And enter text "Tester" for id "last_name"
    And enter text "not-an-email" for id "email"
    And select radio with value "organisation_user"
    And browser validation is disabled for the user form
    And click button with text "Save and continue"
    Then should see an error message with text "You must add a valid email address"

  Scenario: An existing organisation membership cannot be duplicated with another role
    When click link with text "Manage users"
    And select radio with value "yes"
    And click button with text "Continue"
    And enter text "Other" for id "first_name"
    And enter text "Member" for id "last_name"
    And enter text "OTHER@EXAMPLE.GOV.UK" for id "email"
    And select radio with value "organisation_user"
    And click button with text "Save and continue"
    Then should see an error message with text "This user already has a profile in this organisation. Edit the existing profile."
    And User model with email "other@example.gov.uk" should exist with "organisation_lead" user role

  Scenario: GovAssure lead can edit user profile role
    Given the user "alice@example.gov.uk" exists
    And User "alice@example.gov.uk" has the profile "Organisation user" assigned in "Ministry of Agriculture"
    Given Think time 1 seconds
    Then they should see page title "GovAssure lead - My account - other - Assess and manage your council's cyber resilience - GOV.UK"
    And a button with text "Start a self-assessment"
    And link with text "Your organisation details"
    And link with text "Manage users"
    When click link with text "Manage users"
    Then they should see page title "Manage users - other - Assess and manage your council's cyber resilience - GOV.UK"
    Then they should see a table including value "alice@example.gov.uk"
    And link with text "Change"
    And link with text "Remove"
    When click link in table row containing value "alice@example.gov.uk" with text "Change"
    Then they should see page title "Manage user - other - Assess and manage your council's cyber resilience - GOV.UK"
    And enter text "Tester" for id "last_name"
    And select radio with value "organisation_lead"
    And click button with text "Save and continue"
    Then they should see page title "Manage user - other - Assess and manage your council's cyber resilience - GOV.UK"
    Then they should see a summary card with header "Ministry of Agriculture" keys "Full name, Email address, User role" and values "alice Tester, alice@example.gov.uk, GovAssure lead"
    And a button with text "Change"
    And click button with text "Save and continue"
    Then User model with email "alice@example.gov.uk" should exist with "organisation_lead" user role
