Feature: Recover from a page that cannot be found

  Background:
    Given the application is running
    And cookies have been "accepted"

  Scenario: Signed-out user returns to the start page
    When the user visits a page that does not exist
    Then the page response status is 404
    And the approved page not found guidance is displayed
    And the error recovery link is "Go to the start page" with destination "/"
    When click link with text "Go to the start page"
    Then they should see page title "Start page  - Assess and manage your council's cyber resilience - GOV.UK"

  Scenario: Signed-in user returns to their dashboard
    Given Organisation "Ministry of Agriculture" of type "ministerial-department" exists with systems "System 1"
    And the user "other@example.gov.uk" exists
    And User "other@example.gov.uk" has the profile "GovAssure lead" assigned in "Ministry of Agriculture"
    And the user signs in with One Login as "other@example.gov.uk"
    When the user visits a page that does not exist
    Then the page response status is 404
    And the approved page not found guidance is displayed
    And the error recovery link is "Go to your dashboard" with destination "/my-account/"
    When click link with text "Go to your dashboard"
    Then check user is logged in against organisation "Ministry of Agriculture"
