@cookies
Feature: Cookie notice and settings
  People can explicitly accept or reject optional analytics and change their choice later.

  Background:
    Given the application is running

  Scenario: A first visit shows the notice in the approved position
    Then the cookie notice is below the service navigation and above the phase banner
    And a button with text "Accept analytics cookies"
    And a button with text "Reject analytics cookies"
    And link with text "View cookies"

  Scenario: The notice follows users across pages until a choice is saved
    When I navigate directly to "/public/help/"
    Then the cookie notice is below the service navigation and above the phase banner
    When I navigate directly to "/public/privacy/"
    Then the cookie notice is below the service navigation and above the phase banner
    And no analytics preference has been saved

  Scenario Outline: Choices on a direct Help entry return users to Help
    When I open the help page before cookie settings
    Then the cookie notice is below the service navigation and above the phase banner
    When click button with text "<action> analytics cookies"
    Then the analytics preference "<preference>" is saved and confirmed
    And the confirmation links back to the originating page
    When I follow the cookie confirmation return link
    Then I am back on the originating page
    And the cookie notice is absent
    When I navigate directly to "/public/privacy/"
    Then the cookie notice is absent

    Examples:
      | action | preference |
      | Accept | true       |
      | Reject | false      |

  Scenario: View cookies preserves a non-Start origin through saving
    When I open the help page before cookie settings
    And click link with text "View cookies"
    Then cookie settings has no selection or confirmation
    When I choose analytics preference "false"
    And click button with text "Save cookie settings"
    Then the analytics preference "false" is saved and confirmed
    And the confirmation links back to the originating page
    When I follow the cookie confirmation return link
    Then I am back on the originating page
    And the cookie notice is absent

  @one_login
  Scenario: Signed-in users entering a bookmarked page can make a choice there
    Given Organisation "Ministry of Agriculture" of type "ministerial-department" exists with systems "System 1"
    And the user "admin@example.gov.uk" exists
    And User "admin@example.gov.uk" has the profile "GovAssure lead" assigned in "Ministry of Agriculture"
    When the user signs in with One Login as "admin@example.gov.uk"
    Then page contains text "My GovAssure lead account" in header
    And the cookie notice is below the service navigation and above the phase banner
    When I navigate directly to "/my-account/view-draft-assessments/"
    Then the cookie notice is below the service navigation and above the phase banner
    When click button with text "Reject analytics cookies"
    Then the analytics preference "false" is saved and confirmed
    And the confirmation links back to the originating page
    When I follow the cookie confirmation return link
    Then I am back on the originating page
    And the cookie notice is absent

  Scenario Outline: Both banner choices navigate to Cookies with the same confirmation
    When click button with text "<action> analytics cookies"
    Then the analytics preference "<preference>" is saved and confirmed
    And the confirmation links back to the Start page
    When I follow the cookie confirmation return link
    Then the cookie notice is absent
    When I open cookie settings
    Then the analytics radio "<preference>" is selected without a confirmation

    Examples:
      | action | preference |
      | Accept | true       |
      | Reject | false      |

  Scenario: View cookies does not make a choice
    When click link with text "View cookies"
    Then cookie settings has no selection or confirmation
    And no analytics preference has been saved

  Scenario: The footer opens settings without a success banner
    When click link with text "Cookies"
    Then cookie settings has no selection or confirmation

  Scenario Outline: Save a preference from settings
    When I open cookie settings
    And I choose analytics preference "<preference>"
    And click button with text "Save cookie settings"
    Then the analytics preference "<preference>" is saved and confirmed
    When I refresh cookie settings
    Then the analytics radio "<preference>" is selected without a confirmation

    Examples:
      | preference |
      | true       |
      | false      |

  Scenario Outline: Change or save an existing preference again
    When I open cookie settings
    And I choose analytics preference "<original>"
    And click button with text "Save cookie settings"
    Then the analytics preference "<original>" is saved and confirmed
    When I choose analytics preference "<next>"
    And click button with text "Save cookie settings"
    Then the analytics preference "<next>" is saved and confirmed

    Examples:
      | original | next  |
      | true     | false |
      | false    | true  |
      | true     | true  |
      | false    | false |

  Scenario: Saving without a selection asks for a choice
    When I open cookie settings
    And click button with text "Save cookie settings"
    Then cookie settings asks for an analytics choice
    And no analytics preference has been saved

  Scenario Outline: Return to the originating page after validation and repeated saves
    When I open the help page before cookie settings
    And click link with text "Cookies"
    And click button with text "Save cookie settings"
    Then cookie settings asks for an analytics choice
    When I choose analytics preference "<preference>"
    And click button with text "Save cookie settings"
    Then the analytics preference "<preference>" is saved and confirmed
    And the confirmation links back to the originating page
    When I refresh cookie settings
    Then the analytics radio "<preference>" is selected without a confirmation
    When click button with text "Save cookie settings"
    Then the analytics preference "<preference>" is saved and confirmed
    And the confirmation links back to the originating page
    When I follow the cookie confirmation return link
    Then I am back on the originating page

    Examples:
      | preference |
      | true       |
      | false      |

  Scenario Outline: Both journeys work from a direct Help entry without JavaScript
    Then the cookie journey works without JavaScript for "<preference>"

    Examples:
      | preference |
      | true       |
      | false      |

  Scenario Outline: A persistent choice survives a new browser session
    When click button with text "<action> analytics cookies"
    Then the analytics preference "<preference>" is saved and confirmed
    And the preference "<preference>" survives a new browser session

    Examples:
      | action | preference |
      | Accept | true       |
      | Reject | false      |

  Scenario: Cookie controls fit a narrow screen and work with a keyboard
    Then the cookie journey works on a narrow screen with a keyboard

  Scenario Outline: Analytics starts only after acceptance and stops on withdrawal
    Then analytics requests follow the saved cookie preference after banner "<action>"

    Examples:
      | action |
      | Accept |
      | Reject |

  Scenario: Incomplete, invalid and expired choices cannot enable analytics
    Then analytics stays off without a valid saved choice

  Scenario: A signed-in user can save draft assessment details after rejecting analytics
    Given Organisation "Ministry of Agriculture" of type "ministerial-department" exists with systems "System 1, System 2"
    And the user "other@example.gov.uk" exists
    And User "other@example.gov.uk" has the profile "GovAssure lead" assigned in "Ministry of Agriculture"
    And cookies have been "rejected"
    And the user signs in with One Login as "other@example.gov.uk"
    When click button with text "Start a self-assessment"
    And click link with text "Provide system details"
    And select select box with value "System 2"
    And click button with text "Save and continue"
    And click link with text "Provide system details"
    Then the saved system is "System 2" and analytics is still rejected
