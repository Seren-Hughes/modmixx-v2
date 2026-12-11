# modmixx
![modmixx am i responsive screenshot](docs/images/screenshots/modmixx-mockup-devices-screenshot.png)

## Tech Stack
![Python](https://img.shields.io/badge/Python-3.12-blue?style=flat&logo=python&logoColor=white)
![Django](https://img.shields.io/badge/Django-6.0.3-092E20?style=flat&logo=django&logoColor=white)
![JavaScript](https://img.shields.io/badge/JavaScript-ES6+-F7DF1E?style=flat&logo=javascript&logoColor=black)
![AWS](https://img.shields.io/badge/AWS-S3-FF9900?style=flat&logo=amazon-aws&logoColor=white)
![Google OAuth](https://img.shields.io/badge/OAuth-Google-4285F4?style=flat&logoColor=white)
![OpenAI Moderations](https://img.shields.io/badge/OpenAI-Moderations%20API-412991?style=flat&logo=openai&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-336791?style=flat&logo=postgresql&logoColor=white)
![Bootstrap](https://img.shields.io/badge/Bootstrap-5-7952B3?style=flat&logo=bootstrap&logoColor=white)
![Heroku](https://img.shields.io/badge/Heroku-430098?style=flat&logo=heroku&logoColor=white)

# Table of Contents

1. [Project Overview](#project-overview)
2. [Purpose, Industry Context and Objectives](#purpose-industry-context-and-objectives)
3. [Concept Goals](#concept-goals)
4. [Core Features](#core-features)
5. [Future Features](#future-features)
6. [Planning](#planning)
   - [Wireframes](#wireframes)
   - [Colour Palette](#colour-palette)
7. [Accessibility](#accessibility)
   - [Colour Contrast & Visual Design](#colour-contrast--visual-design)
8. [Typography](#typography)
9. [Design Process & Documentation](#design-process--documentation)
10. [Site Map](#site-map)
11. [User Flow Diagrams](#user-flow-diagrams)
12. [ERD](#erd)
13. [Agile Project Management](#agile-project-management)
14. [Themes, Epics, and User Stories](#themes-epics-and-user-stories)
    - [Theme 1: Onboarding & Identity](#theme-1-onboarding--identity)
      - [Epic 1.1: Homepage Welcome](#epic-11-homepage-welcome)
      - [Epic 1.2: Navigation](#epic-12-navigation)
      - [Epic 1.3: User Accounts](#epic-13-user-accounts)
    - [Theme 2: Music Sharing & Discovery](#theme-2-music-sharing--discovery)
      - [Epic 2.1: Track Uploads](#epic-21-track-uploads)
      - [Epic 2.2: Track Feed](#epic-22-track-feed)
      - [Epic 2.3: Comments](#epic-23-comments)
    - [Theme 3: Belonging & Connection](#theme-3-belonging--connection)
      - [Epic 3.1: User Profiles](#epic-31-user-profiles)
      - [Epic 3.2: Monthly Challenges](#epic-32-monthly-challenges)
    - [Theme 4: Trust & Support](#theme-4-trust--support)
      - [Epic 4.1: Static Information Pages](#epic-41-static-information-pages)
      - [Epic 4.2: Contact & Support](#epic-42-contact--support)
    - [User Stories for Future Features](#user-stories-for-future-features)
15. [Fibonacci Sequence for Estimation](#fibonacci-sequence-for-estimation)
16. [GitHub Projects & Agile Implementation](#github-projects--agile-implementation)
17. [Technologies Used](#technologies-used)
    - [Languages & Frameworks](#languages--frameworks)
    - [Frontend Technologies & UI](#frontend-technologies--ui)
    - [JavaScript APIs & Browser Features](#javascript-apis--browser-features)
    - [Backend & Database](#backend--database)
    - [Authentication & Security](#authentication--security)
    - [Cloud Services & APIs](#cloud-services--apis)
    - [File Processing](#file-processing)
    - [Development & Deployment](#development--deployment)
    - [Code Quality Tools](#code-quality-tools)
18. [Site Features](#site-features)
19. [Deployment](#deployment)
20. [Testing](#testing)
21. [Future Enhancements](#future-enhancements)
22. [Credits & References](#credits--references)
23. [Acknowledgements](#acknowledgements)

## Project Overview

**modmixx** is a web-based platform designed to foster creativity and collaboration among music makers of all skill levels. It provides a safe, inclusive space where users can share unfinished ideas, learn from others, and build meaningful connections. The platform prioritises creativity over perfection and community over competition, offering an alternative to traditional self-promotion-focused platforms.

[Live Site](https://modmixx.tech/) 

*Note: Currently hosted on Heroku with eco dynos - initial load may take 10-15 seconds as dynos require wake-up time after periods of inactivity*

---
 

## Purpose, Industry Context and Objectives

The music industry is undergoing significant transformation, presenting both challenges and opportunities for independent artists. With declining revenue from streaming platforms and the rise of AI-generated content, original, human-made music risks being undervalued. Despite these shifts, the demand for creativity, connection, and community in music remains as strong as ever.

Simultaneously, music creation tools have become more accessible than ever before. The market for both professional and hobbyist hardware continues to thrive, from analogue synthesizers to MIDI controllers. Additionally, powerful free software including Digital Audio Workstations (DAWs), VST plugins, and sample libraries have dramatically lowered barriers to entry, empowering a new generation of creators. This democratisation of production tools has expanded the community of music makers, creating a need for platforms that genuinely support their creative journey.

**modmixx** addresses this gap by providing a dedicated space where music creators of all skill levels can share, experiment, and grow without the pressure of perfection or competition that characterises existing platforms. Unlike traditional social media that prioritises polished content and algorithmic visibility, modmixx fosters authentic creativity, collaboration, and experimentation.

The platform's focus on authentic creativity and community building creates natural opportunities for meaningful partnerships with the hardware and software brands that creators use daily. When users share their creative processes and the tools that enable their work, it builds genuine, trust-based connections between creators and the brands that support their journey.

With its emphasis on inclusivity and authentic connection, modmixx has the potential to evolve into a thriving, user-driven platform that truly empowers creators while establishing valuable partnerships that benefit the entire community.

---

## Concept Goals

- **Creative Playground**: A space for users to upload musical ideas, sketches, and tracks without fear of judgment.
- **A Safe & Inclusive Space**: Prioritises a safe and welcoming environment for all creators, with a focus on amplifying voices often underrepresented in the music industry.
- **Learning Through Sharing**: Encourages users to share their creative processes (e.g., DAW, techniques, effects) to inspire and educate others.
- **Community & Feedback**: Promotes thoughtful, collaborative feedback rather than criticism.
- **Connection, Not Clout**: Eliminates follower counts to focus on genuine creative exchange rather than competition.

---

## Core Features

- **Welcome Page**: Introduces users to the platform and its values.
- **Navigation Bar**: Provides intuitive access to key sections.
- **User Authentication**: Secure registration, login, and logout functionality. After login, users without a completed profile go to profile setup; users with a profile go to their own profile page. A username is required for the profile URL. Logout is POST-only, and email verification is optional (`ACCOUNT_EMAIL_VERIFICATION = "optional"`).
- **Track Uploads**: Allows users to upload tracks with metadata (title, DAW used, description, optional image, optional monthly-challenge link, and a "feedback wanted" flag). Audio is parsed with Mutagen before storage.
- **Main Feed**: Displays user uploads for discovery and engagement — the first page shows the 5 newest approved tracks, then infinite scroll loads 5 more at a time. The feed can be filtered to feedback-wanted tracks (`?feedback_wanted=1`) or tracks from followed users (`?following=1`).
- **Custom Audio Player**: Shared by the feed, track detail, and profile pages, with waveform visualisation and an optional spectrogram. Playback is driven by the `<audio>` element; waveform/spectrogram analysis fetches audio through a same-origin stream proxy (see Site Features).
- **Commenting System**: Enables collaborative feedback on tracks.
- **Likes & Reporting**: Users can like/unlike tracks and report tracks for staff review.
- **User Profiles**: Includes pronouns, bio, profile picture, and uploaded tracks, plus one-way following of other users.
- **Monthly Challenges**: Current-challenge page and challenge submission listings with sorting and a feedback-wanted filter.
- **Direct Messaging**: Logged-in users can start conversations and exchange messages (blocking/reporting and email notifications are not yet implemented).
- **Staff Dashboard**: Staff-only overview and moderation queue for pending tracks and profile pictures.
- **Static Pages**: Includes About, Community Guidelines, and 404 pages.
- **Contact Form**: Allows users to provide feedback or request support.

---

## Future Features

- **Learning Content**: Tutorials, masterclasses, and mentorship opportunities featuring a diverse range of artists and producers to ensure representation and broad perspectives.
- **Collaboration Tools**: Shared project spaces and collaboration requests (direct messaging itself is now implemented; see Core Features).
- **Forum**: A dedicated space for sharing free resources and discussions.
- **Blog Section**: Updates and insights from the community.
- **Messaging Safety & Notifications**: Blocking/reporting within direct messages, and email notifications for new messages, comments, and follows.
- **Video Integration** *(deferred)*: Support for short performance video uploads and sharing. Deferred per `docs/video-track-research.md` — the recommendation there is not to schedule video build work unless video sharing becomes a stated user need.
- **Listening Parties**: Real-time collaborative listening sessions. Recreating the feel of in-person jam sessions and open mic nights.



## Planning

### Wireframes

#### Welcome Landing Page
![Landing Page Wireframe](docs/images/wireframes/landing-page-wireframes.jpg)

#### Sign Up Page
![Sign Up Page Wireframe](docs/images/wireframes/signup-wireframes.jpg)

#### Profile Setup Page
![Profile Setup Page Wireframe](docs/images/wireframes/profile-setup-wireframes.jpg)

#### Log In Page
![Log In Page Wireframe](docs/images/wireframes/login-wireframes.jpg)

#### Main Feed Home Page
![Main Feed Home Page Wireframe](docs/images/wireframes/main-feed-home-wireframes.jpg)

#### Individual Post/Track & Comments Page
![Individual Post/Track & Comments Page Wireframe](docs/images/wireframes/individual-track-post-comments-wireframes.jpg)

#### Create Post Form
![Create Post Form Wireframe](docs/images/wireframes/post-track-upload-form-wireframes.jpg)

#### User Profile Page
![User Profile Page Wireframe](docs/images/wireframes/my-profile-page-wireframes.jpg)

#### Edit Profile Page
![Edit Profile Page Wireframe](docs/images/wireframes/edit-my-profile-wireframes.jpg)

#### About Page
![About Page Wireframe](docs/images/wireframes/about-page-wireframes.jpg)

#### Contact Page
![Contact Page Wireframe](docs/images/wireframes/contact-form-wireframes.jpg)

#### Error Page
![Error Page Wireframe](docs/images/wireframes/error-page-wireframes.jpg)

#### Challenges Feed Page
![Challenges Feed Page Wireframe](docs/images/wireframes/challenges-feed-wireframes.jpg)

#### Challenge Details Page and Submissions
![Challenge Details Page and Submissions Wireframe](docs/images/wireframes/challenge-page-and-submissions-wireframes.jpg)

### Colour Palette
![MVP Colour Palette](docs/images/design/modmixx-colour-palette.png)

**Primary Brand Colours:**
- **Yellow**: #FFD20B 
- **Orange**: #F3682C   
- **Pink**: #F82170 
- **Purple**: #B544D0

**Interface Colours:**
- **Background**: #FFFFFF (Clean white base)
- **Text**: #24343c (Charcoal black for readability)
- **Gradient Backgrounds**: 
  - #FFFCF0 (Pale cream)
  - #FEF6F2 (Soft peach) 
  - #FFF2F6 (Light pink)

**Design Approach:**
The interface emphasises clean white space and visual breathing room, with subtle pale gradient backgrounds in near off-white tones (#FFFCF0 → #FEF6F2 → #FFF2F6). This creates a way to introduce colour without overwhelming the user experience. Interactive elements feature vibrant orange-to-pink gradients with white text for clear call-to-action visibility, while maintaining accessibility and readability throughout.

*Note: The MVP colour palette is documented in detail, while the complete brand palette is maintained in CSS custom properties for consistent design system implementation and future development phases.*

## Accessibility

#### Colour Contrast & Visual Design

Accessibility was prioritised from the planning phase through implementation and testing. Colour contrast ratios were carefully evaluated and tested throughout the development process to ensure WCAG compliance.

**Planning Phase:**
- Colour contrast combinations were evaluated during design planning using WebAIM contrast checker
- Multiple contrast scenarios documented on Miro planning board with screenshots
- Accessibility considerations informed colour palette decisions from the start

**Implementation Phase:**
- Continuous contrast testing during development using eyedropper tools and WebAIM contrast checker
- Strategic design decisions made to enhance readability and user experience, including:
  - Hero overlay gradient with 70% opacity for sufficient background contrast
  - Gradient overlay prevents hero image from detracting attention from CTA buttons and headline
  - Text shadows and box shadows added to improve text legibility over images
  - White text on gradient overlays tested for contrast ratios

**Example - Hero Section Design Strategy:**
```css
/* Hero brand pink to orange gradient overlay for contrast enhancement */
.hero-gradient-overlay {
    background: linear-gradient(135deg, rgba(248,33,112,0.7) 0%, rgba(243,104,44,0.7) 100%);
} 

/* Deep burgundy text shadow for enhanced readability */
.hero-text {
    text-shadow: 0px 3px 20px rgba(84, 6, 35); 
}

```

### Typography


**Primary Fonts:**
**Nunito** - Main body font, clean and highly readable
![Nunito](docs/images/design/google-font-nunito.png)

**Raleway** - Headlines and subheadings in bold weights for visual hierarchy
![Raleway](docs/images/design/google-font-raleway.png)

**Design Strategy:**
Both fonts were chosen for exceptional readability across devices and accessibility compliance. Raleway's versatile weight range (100-900) provides strong visual hierarchy for headlines and taglines, while Nunito ensures comfortable reading for body content.

### Design Process & Documentation

For a comprehensive view of the complete design process, brainstorming, and planning documentation, visit the project planning board:

**[View Complete Design Process on Miro →](https://miro.com/app/live-embed/uXjVIjLi6S0=/?embedMode=view_only_without_ui&moveToViewport=-9757%2C-5087%2C50008%2C25645&embedId=323941935999)**

**What's Included:**
- **User Research & Personas** - Understanding target users and their needs
- **Visual Mood Boards** - Design inspiration and aesthetic direction
- **Agile Planning & Sprint Management** - User story mapping and iteration planning
- **Retrospectives & Learning Documentation** - Continuous improvement throughout development
- **Technical Architecture Planning** - Database design and system architecture decisions

*The Miro board contains planning and research documentation that informed the development of this MVP, demonstrating the iterative design process from initial concept through to final implementation.*

### Site Map
![Site Map](docs/images/diagrams/modmixx-site-map-mvp.jpg)

### User Flow Diagrams

#### User Flow for New User Sign Up
![User Flow for New User Sign Up](docs/images/diagrams/user-flow-1.jpg)

#### User Flow for Existing User Posting a Challenge Track
![User Flow for Existing User Posting a Challenge Track](docs/images/diagrams/user-flow-2.jpg)

*Note: This user flow was drawn up when monthly challenges were strategically deferred from the MVP scope to prioritise core platform features. Monthly challenges have since been implemented after the MVP (see Core Features and Site Features).* 

#### User Flow for User Commenting on a Track
![User Flow for User Commenting on a Track](docs/images/diagrams/user-flow-3.jpg)

#### User Flow for User Editing Their Profile
![User Flow for User Editing Their Profile](docs/images/diagrams/user-flow-4.jpg)

### ERD 

*Entity Relationship Diagram showing the core data structure: User authentication, Profile management, Track uploads with S3 storage (PATH), Comments, and Contact form functionality.*

![ERD](docs/images/diagrams/modmixx-core-erd.png)



# Agile Project Management

Agile methodology was used for project management, with a focus on iterative development and reassessment. The project was broken down into manageable themes, epics, and user stories to ensure a user-centered approach to development. 

### User Personas
Personas were created to represent the target users of the application, helping to guide design and development decisions.

<details>
<summary><strong>User Persona 1: Ava - The Curious Hobbyist</strong></summary>

**Uses:** Freeware like GarageBand, BandLab  
**Experience Level:** Beginner / Hobbyist  
**Age Range:** 18–30  
**Pronouns:** She/Her

**Goals:**
- Share early music ideas without fear of judgment  
- Learn how other people build tracks (DAW, FX chains, etc.)  
- Connect with other female/female-identifying and non-binary producers

**Frustrations:**
- Other platforms feel performative, competitive, or male-dominated  
- Gets little to no feedback - just likes/hearts  
- Feels like there's an “entry bar” just to post anything

**Needs:**
- A space where messy creativity is celebrated  
- Encouragement to grow, not perform
- A safe space with protections against toxic or inappropriate interactions

**User Story:**  
_As a beginner producer, I want to upload unfinished tracks without fear, so that I can get support and learn from others._

</details>

<details>
<summary><strong>User Persona 2: Jules - The Burnt-Out Pro</strong></summary>

**Uses:** Ableton Live, plugins like Serum  
**Experience Level:** Professional / Advanced  
**Age Range:** 30–45  
**Pronouns:** They/Them

**Goals:**
- Explore new genres outside of “client work”  
- Give back by mentoring or helping beginners  
- Play without branding pressure

**Frustrations:**
- Platforms feel like an extension of work/branding  
- Feels pressure to always share “portfolio-ready” content  
- Doesn't want to keep curating a public persona

**Needs:**
- A low-stakes, fun space to make weird music  
- Opportunities to teach/share knowledge organically

**User Story:**  
_As an experienced producer, I want to share ideas without “branding,” so that I can reconnect with music as play._

</details>

<details>
<summary><strong>User Persona 3: Diane - The Rediscovering Creative</strong></summary>

**Background:** Recently became an empty nester. Used to write songs and dabble in music 30 years ago but stopped when life got busy. Now exploring digital music tools (DAWs, loops, etc.) and wants a hobby that feels meaningful and social.

**Goals:**
- Reconnect with her creative side  
- Learn digital music production at her own pace  
- Be part of a kind, intergenerational community

**Frustrations:**
- Feels too old for YouTube comment sections, Discord servers or TikTok  
- Tech culture feels like it’s “not for her”  
- Intimidated by forums that assume prior knowledge  
- Real life social circle doesn't share her interest in producing beats

**Needs:**
- A gentle, welcoming space with no age assumptions  
- Encouragement and space to learn

**User Story:**  
_As an older woman rediscovering music, I want to find a friendly space that values creative exploration, so that I feel confident sharing and learning without judgment or pressure to be “pro.”_

</details>

<details>
<summary><strong>User Persona 4: Emmi - The Shy Beginner</strong></summary>

**Uses:** Logic Pro, sometimes GarageBand on iPad  
**Experience Level:** Beginner - Intermediate  
**Age Range:** 16–25  
**Pronouns:** She/Her

**Goals:**
- Share a track for the first time  
- Connect with others at a similar level  
- Be inspired by others who post “in-progress” music

**Frustrations:**
- Intimidated by polished production  
- Doesn’t feel “good enough” to belong on music platforms  
- Scared of negative or no feedback

**Needs:**
- A welcoming, feedback-focused space  
- Examples of imperfection being OK

**User Story:**  
_As a beginner learning music production, I want to share my work without judgment, so I can build confidence._

</details>

<details>
<summary><strong>User Persona 5: Jesse - The Experimental Collaborator</strong></summary>

**Uses:** Avid Pro Tools  
**Experience Level:** Intermediate  
**Age Range:** 18–30  
**Pronouns:** He/Him

**Goals:**
- Build creative friendships through music  
- Collaborate on experimental projects  
- Find others to collab with or remix

**Frustrations:**
- Forums and collab spaces often feel cliquey, competitive, or ego-driven  
- Finds online collabs break down due to miscommunication or lack of follow-through  
- Misses the community vibe of in-person jam sessions  
- Finds algorithmic platforms reward polish over playfulness

**Needs:**
- A platform that encourages collaboration through openness and shared values  
- Clear ways to indicate openness to collab or remix  
- Community norms that reward sincerity and creativity over self-promotion  
- A vibe that feels like “a band room online” - playful, trusting, inspiring

**User Story:**  
_As a seasoned music producer who thrives on collaboration, I want to find a space where experimentation is encouraged and users are open to sharing project files or stems, so that I can co-create without the pressure of perfection or self-promotion._

</details>

<details>
<summary><strong>Site Owner - Developer</strong></summary>

**Uses:** Ableton Live  
**Experience Level:** Professional / Advanced  

**Goals:**
- Build a welcoming community for music creativity  
- Reduce barriers to entry for people in music tech  
- Focus on fun, honesty, connection, learning - not performance or clout  
- A music producers hangout/playground

**Frustrations:**
- Music spaces dominated by perfectionism and ego  
- Toxic gatekeeping in production communities  
- Beginners feeling too intimidated to start

**User Story:**  
_As the developer, I want to build a platform that encourages authenticity over polish, so that music creators of all levels and backgrounds feel they belong._

</details>


## Themes, Epics, and User Stories
The project was organised into themes, epics, and user stories to ensure a user-centered approach to development. Each theme represents a key area of focus, with epics breaking down larger goals into manageable user stories.

## **Theme 1: Onboarding & Identity**

### **Epic 1.1: Homepage Welcome**

### User Stories:

|Story Number       |  User Story |  Story Point |
|-------|---|---|
|**1.1.1** |  _As a new visitor, I want to see a welcoming message and clear call to action, so that I    understand what the site is for and feel encouraged to join._ |  2 |
|**1.1.2** |  _As a returning user, I want a quick log in option, so that I can easily access my account._ |  2 |

### **Epic 1.2: Navigation**

### User Stories:

|Story Number       |  User Story |  Story Point |
|-------|---|---|
|**1.2.1** |  _As a logged-out user, I want clear links to log in, sign up, and learn more, so that I can easily navigate the site._ |  3 |
|**1.2.2** |  _As a logged‑in user, I want navigation to change dynamically, so I can access relevant parts of the site like feed and profile._ |  5 |

### **Epic 1.3: User Accounts**

### User Stories:

| Story Number | User Story                                                                                                              | Story Point |
| ------------ | ----------------------------------------------------------------------------------------------------------------------- | ----------- |
| **1.3.1**    | *As a new user, I want to register with my email address and a secure password, so that I can create an account safely.* | 5          |
| **1.3.2**    | *As a returning user, I want to log in with my credentials, so that I can access my profile and uploads.*               | 3           |
| **1.3.3**    | *As a logged-in user, I want to log out securely, so that my session ends safely.*                                      | 2          |


## **Theme 2: Music Sharing & Discovery**

### **Epic 2.1: Track Uploads**

**Note:** Track tagging (the "feedback wanted" flag) was deferred from the MVP and has since been implemented; see Site Features.

### User Stories:

|Story Number | User Story                                                                                                                                     | Story Point |
| ------------ | ---------------------------------------------------------------------------------------------------------------------------------------------- | ----------- |
| **2.1.1**    | *As a user, I want to upload a music track with a title, DAW used, description, and image, so that others can understand my creative process.* | 8          |
| **2.1.2**    | *As a user, I want to tag my upload with 'feedback wanted' so that others know I am looking for constructive feedback.* _**(Future Release)**_                        | 5           |
| **2.1.3**    | *As a user, I want to edit or delete my uploaded track post, so that I can update or remove content if needed.*                                   | 5           |

### **Epic 2.2: Track Feed**

### User Stories:

|Story Number | User Story                                                                                                               | Story Point |
| ------------ | ------------------------------------------------------------------------------------------------------------------------ | ----------- |
| **2.2.1**    | *As a user, I want to scroll through a feed of recent uploads, so that I can discover and listen to other users’ music.* | 5           |
| **2.2.2**    | *As a user, I want to open a track post to see more details and comments, so that I can learn and engage more deeply.*   | 5           |

### **Epic 2.3: Comments**

### User Stories:

| Story Number | User Story                                                                                                  | Story Point |
| ------------ | ----------------------------------------------------------------------------------------------------------- | ----------- |
| **2.3.1**    | *As a user, I want to leave thoughtful comments on tracks, so that I can encourage and engage with others.* | 5           |
| **2.3.2**    | *As a user, I want to edit or delete my own comments, so that I can correct or remove what I wrote.*        | 3           |


## **Theme 3: Belonging & Connection**

### **Epic 3.1: User Profiles**

### User Stories:

| Story Number | User Story                                                                                                      | Story Point |
| ------------ | --------------------------------------------------------------------------------------------------------------- | ----------- |
| **3.1.1**    | *As a user, I want to view and edit my profile (bio, pronouns, image), so that others can understand who I am.* | 5           |
| **3.1.2**    | *As a user, I want to see all my uploaded tracks in one place, so that I can track my creative progress.*       | 3          |


### **Epic 3.2: Monthly Challenges** *(Removed from MVP scope; implemented after the MVP)*

**Strategic MVP Decision:** Monthly challenges were initially planned but strategically deferred from the MVP scope to prioritise core platform functionality. This feature provides maximum value when there's sufficient user adoption and content volume to create meaningful community engagement. The MVP focuses on establishing the foundational user experience authentication, track sharing, and community interaction which are prerequisites for successful challenge participation. Monthly challenges have since been implemented in a post-MVP release (see Core Features).

### User Stories:

| Story Number | User Story                                                                                                      | Story Point |
| ------------ | --------------------------------------------------------------------------------------------------------------- | ----------- |
| **3.2.1**    | *As a user, I want to view the current monthly challenge, so that I can be inspired and participate.* _**(Future Release)**_          | 3           |
| **3.2.2**    | *As a user, I want to see other user submissions for the challenge, so that I feel part of a community effort.* _**(Future Release)**_ | 2           |
| **3.2.3**    | *As a user, I want to upload my monthly challenge, so that my track is grouped with other submissions.*  _**(Future Release)**_ | 2           |


## **Theme 4: Trust & Support**

### **Epic 4.1: Static Information Pages**

### User Stories:

| Story Number | User Story                                                                                                   | Story Point |
| ------------ | ------------------------------------------------------------------------------------------------------------ | ----------- |
| **4.1.1**    | *As a visitor, I want to read about the community and its values, so I know if it’s right for me.*           | 1           |
| **4.1.2**    | *As a user, I want clear community guidelines, so that I understand what’s expected and what’s not allowed.* | 2           |
| **4.1.3**    | *As a user, I want to see a helpful 404/504 page if something is missing, so I’m not confused.*              | 1           |


### **Epic 4.2: Contact & Support**

### User Stories:

| Story Number | User Story                                                                                                         | Story Point |
| ------------ | ------------------------------------------------------------------------------------------------------------------ | ----------- |
| **4.2.1**    | *As a visitor or user, I want to contact the site owner for help or feedback, so that I feel heard and supported.* | 3           |
| **4.2.2**    | *As a user, I want to receive a confirmation message when I submit the form, so I know it went through.*           | 2           |

## User Stories for Future Features
### Learning & Mentorship

| User Story                                                                                                              |
| ----------------------------------------------------------------------------------------------------------------------- |
| *As a beginner/intermediate user, I want access to tutorials, mentorship, and learning content, so that I can improve my skills in a supportive environment.* |
| *As an experienced producer, I want to offer lessons or feedback to others, so that I can give back to the community and share my expertise.* |

### Social & Collaborative Features

| User Story                                                                                                   |
| ------------------------------------------------------------------------------------------------------------ |
| *As a user, I want to follow or friend other users, so that I can stay connected with artists whose work I admire.* |
| *As a user, I want a personalised feed of uploads from users I follow, so that I can easily discover new tracks from my creative circle.*                   |
| *As a user, I want to message or collaborate directly with others, so that we can create music together and stay on track with shared projects.* |


### Community & Forums

| User Story                                                                                                     |
| -------------------------------------------------------------------------------------------------------------- |
| *As a user, I want a forum or discussion area to ask questions and share production tips, so that I can learn and connect with others.*              |
| *As a user, I want to browse and contribute free production resources, so that I can both benefit from and support the community.* |


## Engagement Tools

| User Story                                                                                           |
| ---------------------------------------------------------------------------------------------------- |
| *As a user, I want to like tracks privately (with no visible counts), so that I can show appreciation without promoting competition.* |
| *As a user, I want to report inappropriate content, so that the community stays safe and welcoming.* |


### Media & Events

| User Story                                                                                           |
| ---------------------------------------------------------------------------------------------------- |
| *As a user, I want to upload and share short performance videos, so that I can showcase my creative process and style.* |
| *As a user, I want to participate in real-time listening parties, so that I can experience the joy of sharing music live with others.* |


#### Fibonacci Sequence for Estimation
The Fibonacci sequence was used for estimating the complexity of user stories, helping to prioritise features and manage workload effectively.

#### Fibonacci Effort vs Risk Matrix
![Fibonacci Effort vs Risk Matrix](docs/images/diagrams/modmixx-fibonacci-matrix.jpg)

## GitHub Projects & Agile Implementation

### Project Management Methodology
This project utilised GitHub Projects with a comprehensive agile approach, implementing MoSCoW prioritisation (Must Have, Should Have, Could Have, Won't Have) combined with iterative development cycles.

[Link to the modmixx Project Boards](https://github.com/users/Seren-Hughes/projects/8) 

### GitHub Projects Kanban Board
<details>
<summary><em>Click to expand</em><br>
MoSCoW prioritised user stories tracked through GitHub Projects with clear priority labels and sub-issue organisation
</summary>

![GitHub Projects Kanban Board](docs/images/screenshots/user-stories-kanban-2.jpg)
</details>

### Iteration Planning & Management
<details>
<summary><em>Click to expand</em><br>
Six iteration cycles with milestone tracking and feature-focused sprint planning
</summary>

![Iteration Board](docs/images/screenshots/iteration-board.png)
</details>

### Project Roadmap & Milestones
<details>
<summary><em>Click to expand</em><br>
Strategic milestone planning with deliverable tracking and timeline management
</summary>

![Project Milestones](docs/images/screenshots/early-iterations-roadmap-progress.jpg)
</details>

### Iteration Breakdown

**Iteration 1: Accounts & Profiles**
- User registration and login functionality
- Profile management system

**Iteration 2: Tracks**
- Audio file upload functionality
- Track display in main feed
- Individual track page creation

**Iteration 3: Comments System**
- Comment model linking to tracks and users
- Comment form and display logic
- Moderation planning

**Iteration 4: AWS + Media Setup** *(Milestone: Storage & Backend)*
- AWS S3 integration for audio and image storage
- Production upload functionality testing
- Moderation implementation

**Iteration 5: UI + Forms + Auth Polish** *(Milestone: Frontend)*
- Bootstrap integration and responsive design
- Custom signup/login form styling
- Navigation and template optimisation
- Content creation 

**Iteration 6: QA + Documentation + Testing** *(Milestones: Testing & Release 1 MVP)*
- Comprehensive testing implementation
- README documentation completion
- Screenshots and UX documentation
- MVP release preparation

**Deferred Feature: Challenges System** *(Planned for Release 2)*
- Monthly challenge model implementation
- Challenge-track linking functionality
- Upload logic extension for challenges

### Agile Development Impact

The agile approach allowed for flexibility and adaptability throughout the project. Regular iterations enabled continuous reassessment of priorities, leading to the strategic deferral of the challenges system to a future release. This ensured that core functionalities were delivered with high quality within the project timeline.

### Planning & Retrospectives Documentation
Detailed iteration planning, retrospectives, and strategic decision-making were documented on the project's Miro board:

[View Miro Planning Board - modmixx Project](https://miro.com/app/board/uXjVIjLi6S0=/?share_link_id=759006025965)


## Technologies Used

### Languages & Frameworks
- **HTML5** - Semantic structure and content
- **CSS3** - Styling, responsive layouts, custom properties
- **JavaScript (ES6+)** - Client-side interactivity and dynamic functionality
- **Python 3.12** - Backend application logic
- **Django 6.0.3** - Full-stack web framework with ORM and templating

### Frontend Technologies & UI
- **Bootstrap 5** - Responsive CSS framework and components
- **Django Crispy Forms 2.4** - Enhanced form rendering and styling
- **Crispy Bootstrap5 2025.6** - Bootstrap 5 integration for forms
- **Google Fonts** - Typography (Nunito, Raleway)
- **Font Awesome** - Iconography

### JavaScript APIs & Browser Features
- **Fetch API** - Modern AJAX for dynamic content loading
- **File API** - Drag-and-drop and file upload handling
- **Intersection Observer API** - Infinite scroll and lazy loading
- **HTML5 Audio API** - Audio playback and management for tracks
- **Bootstrap Modal & Toast API** - Enhanced UI feedback and modal management

### Backend & Database
- **PostgreSQL** - Primary relational database management (psycopg2)
- **Custom User Model** - Email-based authentication system
- **Django Signals** - Automated profile creation and model events
- **dj-database-url 3.0.1** - Database configuration management

### Authentication & Security
- **Django Allauth 65.10.0** - Comprehensive authentication system with Google OAuth
- **Google OAuth 2.0** - Social authentication for Google account sign-up/login
- **Custom Form Validation** - Multi-layered security with regex patterns
- **Honeypot Spam Protection** - Bot detection via hidden form fields
- **File Upload Security** - Type, size, and content validation
- **Content Moderation** - AI-powered filtering for text and images
- **GitGuardian** – Enhanced security monitoring and vulnerability detection

### Cloud Services & APIs
- **AWS S3** - Cloud storage for audio files and images
- **OpenAI Moderations API** - AI-powered content moderation for both text and uploaded images
- **Gmail SMTP** - Email service for contact forms
- **Boto3 1.40.1** - AWS SDK for Python

### File Processing
- **Pillow 11.3.0** - Image processing and validation
- **Mutagen 1.47.0** - Audio file parsing/validation, metadata extraction and duration calculation
- **Python-ULID 3.0.0** - Unique identifier generation for file naming

### Development & Deployment
- **GitHub** - Version control and repository management
- **VSCode** - Code editing and development environment
- **Heroku** - Application hosting and deployment
- **Gunicorn 23.0.0** - WSGI HTTP server for production
- **Whitenoise 6.9.0** - Static file serving in production
- **Django Storages 1.14.6** - Custom storage backends for S3

### Code Quality Tools
- **Black 25.1.0** - Python code formatter
- **Flake8 7.3.0** - Python linting and style guide enforcement
- **isort 6.0.1** - Python import statement sorting
- **djlint 1.36.4** - Django template linting and formatting
- **ESLint** - JavaScript linting and style guide enforcement

### Other Tools
- **GitHub Projects** - For agile project management and issue tracking
- **Miro** - Whiteboarding platform
- **Adobe Photoshop** - Graphic design and image editing
- **Adobe Illustrator** - Vector graphics editing and illustration
- **ChatGPT** - Used to refine written content and improve clarity in documentation. Also utilised for learning alongside traditional documentation and resources.
- **Coolors** - Colour palette generation tool
- **Drawdb** - ERD (Entity Relationship Diagram) design tool
- **Eyedropper** - Colour extraction tool for design


## Site Features

### Welcome & Landing Page
![Welcome Page](docs/images/screenshots/modmixx-home-screenshot.png)

The landing page introduces new visitors to the modmixx community with a clear value proposition and welcoming design. Features include:
- **Hero Section** - Compelling call-to-action with gradient overlay for optimal text contrast
- **Community Values** - Clear messaging about creativity, inclusivity, and collaboration
- **Getting Started** - Streamlined signup/login options prominently displayed
- **Responsive Design** - Optimised experience across all device sizes

<details>
<summary><em>Click to expand the full page</em><br></summary>
<img src="docs/images/screenshots/full-home-screenshot.png" alt="Full Welcome Page Screenshot" width="28%">
</details>

### Dynamic Navigation System
**Contextual navigation that adapts based on user authentication status:**

**Pre-Authentication Navigation**

![Logged out Navbar](docs/images/screenshots/logged-out-navbar.png)

- Clear signup/login options
- Access to About and Contact pages
- Responsive collapse on mobile devices

**Post-Authentication Navigation**

![Logged in Navbar](docs/images/screenshots/signed-in-navbar.png)

- Feed access for track discovery
- Upload functionality for content creation
- Profile management
- Secure logout option

**Mobile-Responsive Design**

![Mobile navbar collapsed](docs/images/screenshots/collapsed-navbar.png)

- Bootstrap 5 collapse component
- Touch-friendly interface
- Maintains full functionality on smaller screens

### User Registration & Authentication

**Multi-Modal Registration System:**
- **Email/Password Registration** - Traditional account creation with validation
- **Google OAuth Integration** - One-click social authentication
- **Profile Setup** - Immediate profile creation with username (required for the profile URL), display name, optional bio, pronouns, and profile image
- **Login Redirect** - After login, users with no profile or no username are sent to profile setup; users with a completed profile are sent to their own profile page (`login_redirect`)
- **Logout** - POST-only (`ACCOUNT_LOGOUT_ON_GET = False`); email verification is optional

### Main Feed

![Main Feed Screenshot](docs/images/screenshots/main-feed-page.png)

### Track Upload & Management System

**Comprehensive Upload Process:**
- **Drag-and-Drop Interface** - Intuitive file selection with visual feedback
- **Multi-Format Support** - Accepts MP3, WAV, FLAC, M4A, AAC, and OGG audio (max 100MB); track images are JPG/PNG/WebP (max 10MB); profile images max 20MB
- **Rich Metadata Collection** - Title, description (max 1000 characters), DAW used, optional cover art, optional monthly-challenge link, and a "feedback wanted" flag (display name max 50 characters)
- **File Validation** - Security checks for file type (claimed content type and extension) and size, plus parsing the audio bytes with Mutagen — a non-audio file renamed to `.mp3` is rejected because it does not parse as audio
- **AWS S3 Integration** - Secure cloud storage
- **Audio Processing** - Automatic duration extraction from the parsed audio


**Content Moderation Pipeline:**
- **Image Analysis** - OpenAI Moderations API (`tracks/services/moderation.py`, `scan_image_bytes`) for inappropriate visual content detection, gated by `IMAGE_MODERATION_ENABLED`
- **Text Moderation** - OpenAI Moderations API (`core/utils.py`, `get_toxicity_score`) for toxicity and inappropriate language detection
- **Multi-Layer Security** - File type validation, size limits, and content scanning
- **Pending Review** - Content that fails image moderation is held as PENDING: hidden from other users, previewable by its owner, and visible in the staff moderation queue
- **Admin Override** - Manual moderation capabilities for edge cases

### Main Feed with Intelligent Loading
_(AKA lazy loading)_

**Initial Content Strategy:**
The main feed implements a performance-optimised loading strategy that balances user experience with server resources:

**Initial Load (5 Tracks):**
- Displays the 5 most recent tracks immediately
- Provides instant content engagement
- Reduces initial page load time
- Optimises AWS S3 data transfer costs - Only loads audio/image files for tracks currently being viewed
- Minimises bandwidth usage - Prevents unnecessary downloads of media files that users may never interact with
- Includes complete track information (audio player, metadata, comments)

**Infinite Scroll Implementation:**

![Infinite scroll/lazy load loading indicator](docs/images/screenshots/infinite-scroll-lazy-load.gif)

*Demonstration with throttled connection speed to show loading behaviour*

**Technical Implementation:**
- **Intersection Observer API** - Efficient scroll detection without performance impact 
- **Loading States** - Visual feedback during content fetching
- **Feed Filters** - `?feedback_wanted=1` narrows the feed to tracks flagged "feedback wanted"; `?following=1` narrows it to tracks from users the signed-in user follows (one-way following)
- **Accurate Counts** - Comment and like counts are annotated with `distinct=True` so joining both relations cannot inflate either count

**Navigation Enhancement:**

![Back to top button smooth scroll](docs/images/screenshots/back-to-top-smooth-scroll.gif)

- **Back to Top Button** - Smooth scroll functionality for long feeds
- **Dynamic Visibility** - Appears/disappears based on scroll position
- **Accessibility Compliance** - Keyboard navigation support

### Custom Audio Player, Waveform & Spectrogram

A single custom player (`static/js/player.js`) is shared by the feed, track detail, and profile pages:

- **One track at a time** - Starting playback on any player pauses the others, whichever page surface started it
- **Waveform** - Peaks are decoded from the track's audio bytes with an `OfflineAudioContext` and cached per track; playback and waveform decoding never share a path, so a decode failure cannot mute a track
- **Spectrogram** - An optional per-player toggle routes playback through Web Audio (`MediaElementSource` → `AnalyserNode`) to draw a live spectrogram; toggling it off only hides the canvas
- **Same-origin stream proxy** - Audio and images are stored publicly in S3, but the bucket has no CORS policy (`AWS_QUERYSTRING_AUTH=False` in `modmixx/settings.py`, and no `Access-Control-Allow-Origin` response), so cross-origin Web Audio analysis would produce silence. Analysis therefore fetches through the same-origin endpoint `/tracks/api/<slug>/audio-stream/` (`track_audio_stream`), which streams the stored file inline for signed-in members viewing an approved track (or the track's owner). Plain playback needs no CORS headers and does not go through the proxy until the spectrogram is enabled
- **No-JS fallback** - Without JavaScript the custom controls stay hidden and the native `<audio>` controls show instead

### Track Detail Page
**Full description of the track and its dedicated comments section**

![Track Detail Page Screenshot](docs/images/screenshots/track-detail-editable.png)

_Only the user who uploaded the track can see edit and delete options_

**View of the track details and comments section by other users** 

![Track Detail Page Screenshot](docs/images/screenshots/track-detail-auth-edit-only.png)

**Delete warning to minimise accidental removals**

_Only the user who uploaded the track can see delete option_

![Track Delete Warning Screenshot](docs/images/screenshots/delete-track-warning.png)

### Interactive Comment System

**Seamless User Experience with AJAX Implementation:**
- **Real-Time Commenting** - Users can comment while listening to tracks without interrupting audio playback
- **Instant Feedback** - Comments appear immediately after submission using AJAX, eliminating page refreshes that would stop the music
- **Uninterrupted Listening Experience** - Essential for music platforms where continuous playback maintains the user's engagement with the track

**Additional Features:**
- **Threaded Comments** - Organised discussion structure

<img src="docs/images/screenshots/comment-threads.png" alt="Threaded comments example" width="80%">

<img src="docs/images/screenshots/comment-edit-delete.png" alt="User comment edit and delete" width="80%">

- **Real-Time Validation** - Immediate feedback on comment length and content
- **Edit/Delete Functionality** - User control over their contributions
- **Moderation Integration** - OpenAI Moderations API powered content filtering for community safety
- **Inert Markup** - HTML tags in comments are stored as plain text rather than rejected; templates autoescape comment content and the edit script sets `textContent`, so markup displays as inert text
- **Responsive Design** - Optimised for mobile and desktop interaction

### AI-Powered Content Moderation

**Single-Provider Moderation Pipeline (OpenAI Moderations API):**

Text and images are both moderated by the **OpenAI Moderations API** (model defaults to `omni-moderation-latest`, set with `OPENAI_API_KEY` / optional `OPENAI_MODERATION_MODEL`). AWS S3 remains the storage provider only — it no longer provides moderation. Both paths use a 5-second timeout with no retries and **fail open**: if the API call fails, the submission is allowed and only the exception type is logged (never the API key or request details).

**Text Content Analysis:**
- **OpenAI Moderations API** - Real-time toxicity detection (`core/utils.py`, `get_toxicity_score`)
- **Threshold** - Callers compare the highest category score against `> 0.7`; above that the text is rejected with a "may contain inappropriate language" (comments: "toxic language") error
- **Instant User Feedback** - Immediate toxic post prevention and user feedback for potentially harmful content, applied to display names, bios, pronouns, usernames, track titles/descriptions, comments, and messages

![OpenAI toxic flagging — historical demonstration recorded with the previous provider; a recapture with the current provider is needed](docs/images/screenshots/toxic-comment-user-feedback.gif)

_The demonstration above was recorded with the previous moderation provider and shows the same user-facing behaviour the OpenAI integration keeps: a potentially toxic comment such as "your music is rubbish" is flagged, the user is notified instantly and prevented from posting it, and when the comment is changed to "your music is great" it is successfully posted. New screenshots/GIFs recorded against the OpenAI Moderations API are still needed._

**Image Content Analysis:**
- **OpenAI Moderations API Integration** - Detects inappropriate visual content (`tracks/services/moderation.py`, `scan_image_bytes`), gated by `IMAGE_MODERATION_ENABLED`
- **Tiered Thresholds** - Illicit categories (`illicit`, `illicit/violent`) flag at 99%; sexual/violence/hate categories flag at 85%; everything else flags at 80%
- **Category Detection** - Identifies harmful content categories, stored as moderation labels
- **Staff Dashboard** - Review and override moderation decisions in the staff moderation queue

![Image moderation demonstration — historical demonstration recorded with the previous provider; a recapture with the current provider is needed](docs/images/test-screenshots/gifs/smoking-moderation.gif)

_The GIF above is a historical demonstration of a flagged image recorded with the previous provider. Image moderation now runs through the OpenAI Moderations API tiers described above, so a new demonstration GIF recorded against the current provider is needed._

![Image moderation demonstration — historical demonstration recorded with the previous provider; a recapture with the current provider is needed](docs/images/test-screenshots/gifs/cheese-plant-pending-moderation.gif)

_The GIF above likewise shows the pending-review flow (flagged content held as PENDING, hidden from other users but previewable by its owner and visible to staff) as recorded with the previous provider; it should be recaptured against the current OpenAI tiers._

### User Profile Management

**Comprehensive Profile System:**
- **Identity Expression** - Pronouns field, bio, profile images
- **Creative Portfolio** - Automatic display of user's uploaded tracks
- **Profile Customisation** - Image upload with validation and processing
- **Following** - One-way following (like Instagram/X): follow/unfollow from a profile, with follower/following counts; no approval step and no separate follower feeds beyond the `?following=1` feed filter

![User Profile Page](docs/images/screenshots/user-profile-page.png)

_Edit profile features are only available on users own profile page_
![Users own profile page](docs/images/screenshots/users-profile-edit-features.png)

### Monthly Challenges

- **Current Challenge Page** - Shows the current monthly challenge and its approved submissions
- **Challenge Detail Pages** - Past challenges remain browsable with their submissions
- **Submissions** - Tracks can be linked to a challenge at upload/edit; only approved submissions are listed, so pending or rejected tracks never surface through a challenge page
- **Sorting & Filtering** - Submissions can be sorted newest, oldest, by title, or most liked (`?sort=`), and narrowed to "feedback wanted" submissions; an unrecognised sort value falls back to newest

### Likes, Reporting & Feedback Wanted

- **Likes** - POST-only like/unlike toggle on the feed and track pages, with a per-user uniqueness constraint so a track cannot be double-counted; AJAX callers get the new state and count as JSON
- **Reporting** - Users can report a track with an optional reason (capped at 500 characters); reports go to the staff moderation queue and are not publicly attributed to the reporter
- **Feedback Wanted** - Uploaders can flag a track as open to feedback; flagged tracks carry a "Feedback wanted" badge and can be isolated in the feed (`?feedback_wanted=1`), profile, and challenge submissions

### Direct Messaging

- **Inbox & Threads** - Logged-in users get an inbox of conversations and per-thread views with read/unread state
- **Starting Conversations** - A conversation can be started from another user's profile; messages are moderated with the same OpenAI text check (`> 0.7`) as other user text, and bodies are capped at 1000 characters
- **Not Yet Implemented** - Message blocking/reporting and email notifications for new messages are future work (see Future Features)

### Staff Dashboard & Moderation Queue

- **Overview** - Staff-only (`staff_member_required`, the same gate as the Django admin) dashboard showing pending track/profile counts, totals, and the most recent tracks and comments
- **Moderation Queue** - Pending tracks and profile pictures listed separately for review, with approve/reject actions and an image re-scan; approving or rejecting updates the item's moderation status immediately
- **Pending Visibility** - Pending content is hidden from other users, previewable by its owner (with a "pending moderation" notice), and visible here to staff — it is not deleted or hidden from everyone

### Static Information Pages

**Community Building Pages:**


<img src="docs/images/screenshots/about-guidelines-screenshot.png" alt="About & Guidelines Page" width="50%">

- **About Page** - Platform mission, values, and community focus
- **Community Guidelines** - Clear expectations for behaviour and content


### Contact & Support System

![Contact Form](docs/images/screenshots/contact-form.png)

**User Support Infrastructure:**
- **Contact Form** - Direct communication channel with site administrators with email confirmation
- **Email Flow** - The admin notification is sent from the site address (`DEFAULT_FROM_EMAIL`, i.e. `EMAIL_HOST_USER`) with the visitor's address in Reply-To (Gmail rejects mail claiming to be from the visitor); the message is saved, a confirmation email is sent to the visitor from the site address, and the view then redirects (POST-redirect-GET) to the success page so a refresh does not resubmit the form
- **Anti-Spam Protection** - Honeypot field and validation, plus reCAPTCHA v3; the contact form has no toxicity moderation
- **User Feedback** - Success/error messaging with clear next steps
- **Responsive Design** - Accessible across all device types

### Consistent Footer Design

**Site-Wide Footer:**

<img src="docs/images/screenshots/home-final-cta-footer.png" alt="full size Footer" width="50%">

**Mobile-Optimised Footer:**

<img src="docs/images/screenshots/small-footer.png" alt="small screen Footer" width="30%">

- **Clean Design** - Minimal, professional appearance
- **Consistent Branding** - Maintains visual identity across all pages
- **Essential Links** - Quick access to key information
- **Responsive Layout** - Adapts seamlessly to different screen sizes

### Error Handling & User Experience

**Comprehensive Error Management:**
- **Custom 404 Pages** - User-friendly error messages with navigation options
- **500 Error Handling** - Server error management

  <img src="docs/images/screenshots/500-error-screenshot.png" alt="500 Error Page" width="40%">

  <img src="docs/images/screenshots/404-screenshot.png" alt="404 Error Page" width="40%">

- **Form Validation** - Real-time feedback and clear error messaging


### Security & Data Protection

- **File Upload Security** - Type validation (audio bytes parsed with Mutagen), size limits
- **User Authentication** - Secure password handling and session management; logout is POST-only and email verification is optional
- **CSRF Protection** - Django built-in cross-site request forgery prevention
- **SQL Injection Prevention** - ORM-based database queries
- **Content Security Policy** - A `SECURE_CSP` header is sent by `ContentSecurityPolicyMiddleware`: `default-src 'self'`, `object-src 'none'`, `frame-ancestors 'none'`, `base-uri`/`form-action 'self'`, with explicit allowlists for the Bootstrap/FontAwesome CDNs, Google Fonts/reCAPTCHA, and S3 media. `'unsafe-inline'` is still present in `script-src` and `style-src` as known debt: it is needed for the `style=""` attributes across the templates and the `onclick` handlers in the social-account templates, and removing it means moving that inline code out first
- **Secure Headers & Cookies** - In production (`DEBUG=False`): SSL redirect and proxy HTTPS header, HSTS for one year including subdomains (`SECURE_HSTS_PRELOAD` deliberately off), and Django's secure cookie defaults; `SECURE_CONTENT_TYPE_NOSNIFF` and `X-Frame-Options: DENY` are always on, and the secure settings stay off in development because they only work over HTTPS

---

# Deployment
## Prerequisites
- Python **3.12**
- Git
- GitHub account
- Heroku account
- AWS account (S3 storage only)
- OpenAI account with an API key (Moderations API for text and image moderation)

---

## 1. Repository Setup

### Option A: Fork an Existing Repository
1. **Navigate to the source repository** on GitHub
2. **Click the "Fork" button** in the top-right corner
3. **Select your account** as the destination for the fork
4. **Choose fork settings**:
   - Keep the same repository name or change it
   - Add a description (optional)
   - Choose to copy only the main branch or all branches
5. **Click "Create fork"**

### Option B: Create New Repository from Template
1. If using a template (like Code Institute's):
   - **Click "Use this template"** → **"Create a new repository"**
   - **Fill in repository details** (name, description, public/private)
   - **Click "Create repository from template"**
2. For a completely new repository:
   - **Go to GitHub** → **Click "New"** button
   - **Enter repository name and settings**
   - **Initialize with README** (recommended)
   - **Choose .gitignore template**: Python
   - **Select license** (optional)

### Clone Repository to Local Machine

#### Method 1: Using VS Code (Recommended for Beginners)
1. **Open VS Code**
2. **Install GitHub extension** if not already installed
3. **Connect GitHub account**:
   - Click **Accounts icon** (bottom-left)
   - **Sign in to GitHub** and authorise VS Code
4. **Clone repository**:
   - Press `Ctrl+Shift+P` (Windows) or `Cmd+Shift+P` (Mac)
   - Type "Git: Clone" and select it
   - Choose **"Clone from GitHub"**
   - **Search and select your repository**
   - **Choose local folder** where you want to store the project
   - **Click "Open in VS Code"** when cloning completes

#### Method 2: Command Line (Terminal/Git Bash)
```bash
# Navigate to where you want to store the project
cd /path/to/your/projects

# Clone the repository (replace with your actual repository URL)
git clone https://github.com/YOUR-USERNAME/YOUR-REPOSITORY-NAME.git

# Navigate into the project folder
cd YOUR-REPOSITORY-NAME

# Open in VS Code (optional)
code .
```
#### Method 3: GitHub Desktop
1. Download and install GitHub Desktop
2. Sign in to your GitHub account
3. Click "Clone a repository from the Internet"
4. Select your repository from the list
5. Choose local path and click "Clone"

Setting Up Git Configuration (First Time Only)
```bash
git config --global user.name "Your Name"
git config --global user.email "your.email@example.com"

# Verify configuration
git config --list
```
Basic Git Workflow for Development
```bash
# Check current status
git status

# Add changes to staging area
git add .                    # Add all changes
git add filename.py          # Add specific file

# Commit changes with descriptive message
git commit -m "Add user authentication system"

# Push changes to GitHub
git push origin main        # Push to main branch

# Pull latest changes from GitHub (before starting work)
git pull origin main
```
#### Branch Strategy (For Team Development)
*Note: This project was developed solo using direct commits to main branch. The branch strategy below is recommended for team collaboration and will be adopted for future development of this project.*
```bash
# Always start from the latest main branch
git checkout main
git pull origin main

# Create a new feature branch for each feature/fix
git checkout -b feature/user-authentication
# or
git checkout -b fix/navbar-mobile-bug
# or  
git checkout -b update/readme-deployment-section
```
---

## 2. Local Development Setup

### 2.1 Virtual Environment
```bash
python -m venv venv

# Activate
# Windows:
venv\Scripts\activate
# macOS/Linux:
source venv/bin/activate

pip install -r requirements.txt
```

### 2.2 Environment Variables
```bash
cp env_example.py env.py
echo "env.py" >> .gitignore
```
- Fill in real values in `env.py`.
- Never commit `env.py`.

### 2.3 Database & Server
```bash
python manage.py migrate
python manage.py createsuperuser   # optional
python manage.py runserver
```

---

## 3. AWS S3 Setup

### 3.1 Create Bucket
1. AWS Console → **S3** → **Create bucket**.
2. Enter unique name + region → configure → **Create bucket**.

### 3.2 Bucket Permissions

**Bucket Policy** (replace `YOUR-BUCKET-NAME`):
```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "PublicReadGetObject",
      "Effect": "Allow",
      "Principal": "*",
      "Action": "s3:GetObject",
      "Resource": "arn:aws:s3:::YOUR-BUCKET-NAME/*"
    }
  ]
}
```

**CORS Configuration:**
No CORS policy is configured on the bucket, and none is needed by the application: media is served from public S3 URLs (`AWS_QUERYSTRING_AUTH=False`), plain `<audio>` playback needs no CORS headers, and the Web Audio waveform/spectrogram analysis fetches bytes through the same-origin `/tracks/api/<slug>/audio-stream/` proxy instead of reading S3 cross-origin (see Custom Audio Player above).

### 3.3 IAM User
1. IAM → **Users** → **Add user** (`django-s3-user`) → **Programmatic access**.
2. Attach policies:
   - `AmazonS3FullAccess`
3. Save **Access Key ID** and **Secret Access Key**.

---

## 4. Google Services Setup

### 4.1 Google OAuth
1. Google Cloud Console → create/select a project.
2. **APIs & Services → Library**: enable
   - **Google+ API** (for OAuth)
3. **APIs & Services → Credentials**:
   - **Create Credentials → OAuth 2.0 Client ID** (type: **Web application**).
   - Configure consent screen (External) and required fields.
   - Authorised redirect URIs:
     - `http://127.0.0.1:8000/accounts/google/login/callback/`
     - `https://your-heroku-app.herokuapp.com/accounts/google/login/callback/`
4. Save **Client ID** and **Client Secret**.

### 4.2 OpenAI Moderations API
1. Create an API key in the OpenAI dashboard.
2. Save it as `OPENAI_API_KEY` (see Environment Variables). The model defaults to `omni-moderation-latest` and can be overridden with `OPENAI_MODERATION_MODEL`.
3. Image moderation runs through the same API and can be switched off with `IMAGE_MODERATION_ENABLED=false`; text moderation fails open (logged by exception type only) with no key.

---

## 5. Heroku Deployment & Hosting

### Important Heroku Considerations
**Performance Note:** Heroku Eco dynos "sleep" after 30 minutes of inactivity and require 10-15 seconds to "wake up" on first access. This is normal behaviour for free/low-cost hosting tiers and does not reflect the application's actual performance once active.

### Required Files
Ensure you have these files in your project root:

- **requirements.txt** - List of Python dependencies
- **Procfile** containing:
  ```
  web: gunicorn modmixx.wsgi
  release: python manage.py migrate
  ```
  The `release` command runs migrations automatically on every deploy.
- **runtime.txt** containing:
  ```
  python-3.12
  ```
  _Note: Use the major.minor version (e.g., `python-3.12`)._


### 5.1 Heroku Account Setup
1. **Create Heroku account** at [heroku.com](https://heroku.com)
2. **Verify your email address**
3. **Complete account setup** 

### 5.2 Heroku CLI Installation & Setup
1. **Download Heroku CLI** from [devcenter.heroku.com/articles/heroku-cli](https://devcenter.heroku.com/articles/heroku-cli)
2. **Install following platform-specific instructions**:
   - **Windows**: Download installer and run
   - **macOS**: Use installer or `brew install heroku/brew/heroku`
   - **Linux**: Use package manager or snap
3. **Verify installation**:
```bash
heroku --version
```
4. **Login to Heroku**:
```bash
heroku login
# Follow the prompts to complete login
```

### 5.3 Deploy via Heroku Dashboard (Recommended if unfamiliar with Heroku)

### Create Heroku App
1. Log into your Heroku Dashboard at [dashboard.heroku.com](https://dashboard.heroku.com/)
2. Click **New** → **Create new app**
3. Enter app details:
   - App name: Must be unique (e.g., `your-project-name`)
   - Region: Choose closest to your users (US/Europe)
4. Click **Create app**

### Connect GitHub Repository
1. Go to **Deploy** tab in your Heroku app dashboard
2. Deployment method section: Click **GitHub**
3. Connect to GitHub:
   - Click **Connect to GitHub**
   - Authorise Heroku to access your GitHub account
4. Search for repository:
   - Enter your repository name
   - Click **Search**
   - Click **Connect** next to your repository

### Configure Automatic Deployments (Optional but Recommended)
1. **In "Automatic deploys" section**:
   - **Select branch**: Usually `main`
   - **Check "Wait for CI to pass before deploy"** (if using CI)
   - **Click "Enable Automatic Deploys"**

2. **What this means**: Every time you push to GitHub, Heroku automatically updates your live site

**Important Considerations:**
- **Testing**: Automated tests run in GitHub Actions (`.github/workflows/tests.yml`) on every push and pull request — Django system check, deploy check, and the test suite — so "Wait for CI to pass before deploy" can be enabled safely. See TESTING.md, "Automated Tests".
- **Security**: Always use environment variables for sensitive data (see section 7: Environment Variables Reference)
- **Branch protection**: Consider enabling branch protection rules on GitHub for additional safety

### Manual Deploy
1. In **Manual deploy** section:
   - Select branch to deploy (usually `main`)
   - Click **Deploy Branch**
   - Wait for build to complete (you'll see build logs)
   - Click **View** to see your live app

### Set Environment Variables via Heroku Dashboard
1. Go to **Settings** tab in your Heroku app
2. Click **Reveal Config Vars**
3. Add each environment variable as key-value pairs:


|Key |	Value Example |
|-------------------------------|----------------------------------|
|SECRET_KEY                     |your-django-secret-key-here      |
|DEBUG                          |False    _**(Always use False in production!)**_                         |
|DATABASE_URL                   |your-database-connection-string   |
|AWS_ACCESS_KEY_ID              |your-aws-access-key               |
|AWS_SECRET_ACCESS_KEY          |your-aws-secret-key               |
|AWS_REGION                     |eu-west-1                         |
|SOCIAL_AUTH_GOOGLE_OAUTH2_KEY  |your-google-client-id             |
|SOCIAL_AUTH_GOOGLE_OAUTH2_SECRET|your-google-client-secret         |
|OPENAI_API_KEY                 |your-openai-api-key               |
|OPENAI_MODERATION_MODEL        |omni-moderation-latest _(optional)_|
|EMAIL_HOST_USER                |your-gmail-address                |
|EMAIL_HOST_PASSWORD            |your-gmail-app-password           |
|IMAGE_MODERATION_ENABLED       |true                              |

4. Click **Add** after entering each key-value pair

### 5.4 Deploy via Heroku CLI (Alternative Method)
#### Create and Deploy

```bash
heroku login
heroku create your-app-name
```

**Set Config Vars:**
```bash
# Django
heroku config:set SECRET_KEY="your-secret-key"
heroku config:set DEBUG=False
heroku config:set DATABASE_URL="your-database-url"

# AWS
heroku config:set AWS_ACCESS_KEY_ID="your-aws-access-key"
heroku config:set AWS_SECRET_ACCESS_KEY="your-aws-secret-key"
heroku config:set AWS_REGION="eu-west-1"

# Google OAuth
heroku config:set SOCIAL_AUTH_GOOGLE_OAUTH2_KEY="your-google-client-id"
heroku config:set SOCIAL_AUTH_GOOGLE_OAUTH2_SECRET="your-google-client-secret"

# OpenAI Moderations API (text and images)
heroku config:set OPENAI_API_KEY="your-openai-api-key"
heroku config:set IMAGE_MODERATION_ENABLED="true"

# Email
heroku config:set EMAIL_HOST_USER="your-gmail-address"
heroku config:set EMAIL_HOST_PASSWORD="your-gmail-app-password"
```


**Release & Setup:**
```bash
git push heroku main
```
**Via Heroku CLI:**
```bash
heroku run python manage.py migrate
```
**Via Console:**
```bash
python manage.py collectstatic --noinput
python manage.py createsuperuser
```
### 5.6 Ongoing Development Workflow
1. Make changes locally
2. Test thoroughly with `python manage.py runserver`
3. Commit and push to GitHub:
```bash
git add .
git commit -m "Description of changes"
git push origin main
```
   - If automatic deploys enabled: Heroku automatically updates
   - If manual deploy needed: Go to Heroku dashboard → Deploy tab → **Deploy Branch**

---

## 6. Post-Deployment

### 6.1 Update Google OAuth Redirect URI
- Use your live Heroku URL:
  - `https://YOUR-HEROKU-APP.herokuapp.com/accounts/google/login/callback/`

### 6.2 Verify Functionality
- Site loads without errors
- User registration
- Google OAuth login
- File uploads to S3
- Static files served
- Emails sent successfully

---

## 7. Environment Variables Reference (`env.py` should contain these variables based on `env_example.py`)
**Always ensure your env.py or .env file is added to your .gitignore and never committed to version control**
```python
import os

# Django
os.environ.setdefault("SECRET_KEY", "your-actual-secret-key")
os.environ.setdefault("DEBUG", "True")  # False for production
os.environ.setdefault("DATABASE_URL", "your-database-url")

# AWS
os.environ.setdefault("AWS_ACCESS_KEY_ID", "your-actual-aws-key")
os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "your-actual-aws-secret")
os.environ.setdefault("AWS_REGION", "eu-west-1")

# Google
os.environ.setdefault("SOCIAL_AUTH_GOOGLE_OAUTH2_KEY", "your-actual-google-client-id")
os.environ.setdefault("SOCIAL_AUTH_GOOGLE_OAUTH2_SECRET", "your-actual-google-client-secret")

# OpenAI Moderations API (text and images)
os.environ.setdefault("OPENAI_API_KEY", "your-actual-openai-key")
os.environ.setdefault("OPENAI_MODERATION_MODEL", "omni-moderation-latest")
os.environ.setdefault("IMAGE_MODERATION_ENABLED", "true")

# Email
os.environ.setdefault("EMAIL_HOST_USER", "your-actual-email")
os.environ.setdefault("EMAIL_HOST_PASSWORD", "your-actual-app-password")
```

---

## 8. Troubleshooting

### Application Won’t Start
```bash
heroku logs --tail
```
- Confirm all config vars are set.
- Ensure `requirements.txt` is current.

## Testing

This project underwent comprehensive testing including manual functionality testing, user acceptance testing, and lighthouse audits. All core features were tested across multiple devices and browsers to ensure consistent performance and user experience.

**[View Complete Testing Documentation →](https://github.com/Seren-Hughes/modmixx/blob/main/TESTING.md)**

*The testing documentation includes detailed test cases, validation reports, device compatibility testing, lighthouse audits, security testing and bugs/issues tracking.*

---
## Future Enhancements

### User Experience Improvements
- **Dark Mode Toggle** - User preference settings for light/dark theme switching
- **Mobile App** - iOS/Android app for improved mobile experience 
- **Version Control for Tracks** - Track revision history showing creative evolution
- **Notifications System** - Email notifications for new messages, comments, and follows (not yet implemented), plus in-app updates for comments, follows, and challenges
- **Video Integration** *(deferred)* - Short performance video uploads. Deferred per `docs/video-track-research.md`: do not schedule build work unless video sharing becomes a stated user need

### Community & Social Features
- **Learning Content Hub** - Tutorials, masterclasses, and workshops featuring diverse artists and producers
- **Shared Project Spaces** - Collaboration requests and shared project spaces (direct messaging, following, and monthly challenges are now implemented; see Core Features)
- **Messaging Safety** - Blocking and reporting within direct messages
- **Forum Integration** - Dedicated spaces for sharing resources, tips, and discussions
- **Listening Parties** - Real-time collaborative listening sessions 

### Enhanced Administration & Moderation
- **Advanced Admin Dashboard** - Analytics and user-engagement metrics on top of the implemented staff dashboard overview
- **Contact Form Management** - Admin panel integration allowing direct email replies to user inquiries with conversation threading
- **Enhanced Moderation Tools** - Bulk actions and automated flagging rules on top of the implemented moderation queue
- **User Management System** - Advanced user roles, suspension capabilities, and community guideline enforcement tools
- **Content Analytics** - Track engagement patterns, popular content types, and community growth metrics

### Future Security & Data Protection Enhancements
_These enhancements were discussed with my mentor Daniel Hamilton, who shared valuable professional industry insights:_
- **Environment Variable Expansion** - Move `ALLOWED_HOSTS` to environment variables to prevent unauthorised site mirroring on similar domains and protect brand integrity
- **Key Rotation System** - Implement regular rotation of API keys and secrets with automated processes
- **Incident Response Protocol** - Establish procedures for immediate key regeneration if credentials are accidentally shared
- **Secret Management Service** - Consider services like [AWS Secrets Manager](https://aws.amazon.com/secrets-manager/) or [HashiCorp Vault](https://www.hashicorp.com/en/products/vault) for enterprise-level secret management
- **Access Monitoring** - Implement logging and alerting for unauthorised access attempts
- **Regular Security Audits** - Scheduled reviews of all authentication and authorisation mechanisms

### Technical & Infrastructure Improvements
- **Content Delivery Network (CDN)** - Global audio streaming optimisation for reduced latency (this would be beneficial for users in different geographical locations and a large user base)
- **Advanced Search & Filtering** - Search by DAW, genre tags, BPM, and other metadata
- **Performance Optimisation** - Database query optimisation and caching strategies for improved load times

### Business & Scalability
- **Beta Testing Program** - Controlled scalability testing with early user feedback collection
- **Cost Optimisation** - Review moderation API usage/costs (text and image moderation now run through the [OpenAI Moderations API](https://openai.com/index/upgrading-the-moderation-api-with-our-new-multimodal-moderation-model/)) and storage solutions
- **Partnership Integration** - Hardware/software brand partnerships with gear showcasing and affiliate programs
- **Paid Features** - Optional paid tiers for increased storage, masterclasses, and exclusive content access (but at a reasonable price point to ensure accessibility and _always maintaining free high value resources for all users_ . Community first.)
- **Scholarship Program** - Funded workshops and masterclasses for creators facing barriers to entry, including those from low-income backgrounds and underrepresented groups in music production. As a platform built from personal experience in the music industry, supporting accessible learning opportunities and fostering inclusivity in the community is fundamental to the modmixx mission.

## Credits & References

### Content & Media

#### Site Images
- Hero Image: [Jona Meza](https://www.pexels.com/photo/woman-playing-disco-music-on-keyboard-12756988/) - Pexels
- Producer wearing orange beanie: [Anna Pou](https://www.pexels.com/photo/a-man-wearing-an-orange-beanie-8132529/) - Pexels
- Mobile music creator: [Unsplash](https://unsplash.com/photos/a-person-using-a-cell-phone-cqFBTqhPKXQ)
- Laptop music creator: [Unsplash](https://unsplash.com/photos/a-person-using-a-laptop-gjqL19jYoAI)

*All demo content below is used under appropriate licenses for demonstration and testing purposes to showcase platform functionality with realistic user-generated content examples.*

#### Demo Audio Files
All demo tracks sourced from [Pixabay](https://pixabay.com/music/) under Creative Commons license:
- "Chill" by lkoliks | "Neuro Synth" by Night City Radio | "Jungle Waves" by DIMMYSAD
- "Under the Arcade Glow" by Runa Mirai | "Slow downtempo chillwave" by Elisaveta Stoycheva
- "Cyberpunk Futuristic City Music" by HitsLab | "Metaverse Event" by HitsLab
- "Cyberpunk" by TuneTrove | "Dark Synthwave" by TurtleBeats

#### Demo Profile & Track Images
- Profile images: [Konstantin Mishchenko](https://www.pexels.com/photo/futuristic-musician-performing-with-keyboards-30124274/) (Pexels), [Studio Shephrd](https://unsplash.com/photos/a-close-up-of-a-cat-wearing-sunglasses-vqSUMebqpUM) (Unsplash)
- Track artwork: Various artists via Unsplash, Pexels, and Freepik

<details>
<summary>View Complete Image Credits</summary>

**Track Artwork Sources:**

**Unsplash Contributors:**
- Adi Goldstein, Harrison Mitchell, Arvind Pillai, MARK ADRIAN, Efe Kurnaz, Olegs Jonins

**Pexels Contributors:**  
- Jess Loiterton

**Freepik Contributors:**
- Wirestock, lucabravo

</details>

### Technical Resources & Learning

#### Core Django & Python
- **[Code Institute](https://codeinstitute.net/)** - Django Blog walkthrough foundational structure
- **[Django Custom User Model](https://testdriven.io/blog/django-custom-user-model/)** - Email-based authentication implementation
- **[Django Documentation](https://docs.djangoproject.com/en/6.0/)** - Templates, pagination, ORM optimisation, validators
- **[Django Project Structure](https://forum.djangoproject.com/t/django-new-project-structure-name/9987/4)** - Best practices

#### Frontend & UI Development  
- **[Bootstrap 5 Documentation](https://getbootstrap.com/docs/5.3/)** - Modal components and responsive framework
- **[CSS Component Architecture](https://medium.com/design-bootcamp/12-steps-to-setting-up-reusable-component-styles-with-css-for-large-scale-%EF%B8%8F-projects-%EF%B8%8F-c8375ee600ea)** - Scalable styling methodology
- **[Django Allauth Styling](https://andypi.co.uk/2024/08/23/how-to-style-django-allauth-pages/)** - Custom authentication forms

#### Security & Authentication
- **[OWASP Security Guidelines](https://owasp.org/)** - File upload vulnerabilities, CSP implementation
- **[Django Security Best Practices](https://docs.djangoproject.com/en/6.0/topics/security/)** - User-uploaded content security
- **[Google OAuth2 Integration](https://dev.to/odhiambo/integrate-google-oauth2-social-authentication-into-your-django-web-app-1bk5)** - Social authentication
- **[Django Allauth Documentation](https://pypi.org/project/django-allauth/)** - Authentication framework

#### JavaScript & Dynamic Features
- **[MDN Web APIs](https://developer.mozilla.org/en-US/docs/Web/API/)** - File API, Intersection Observer, HTML5 Audio
- **[Web.dev Performance](https://web.dev/articles/intersectionobserver)** - Infinite scroll optimisation
- **[Django AJAX Handling](https://www.geeksforgeeks.org/python/handling-ajax-request-in-django/)** - Asynchronous requests

#### Third-Party Services & APIs
- **[OpenAI Moderations API](https://platform.openai.com/docs/guides/moderation)** - Text and image content moderation integration
- **[AWS Documentation](https://docs.aws.amazon.com/)** - S3 storage services

#### Development Tools & Quality
- **[GitHub Sub-Issues Tutorial](https://practicaldev-herokuapp-com.freetls.fastly.net/keracudmore/create-sub-issues-in-github-issues-409m)** - Project management by Kera Cudmore
- **[djlint Documentation](https://www.djlint.com/docs/getting-started/)** - Django template linting
- **[PEP 257](https://peps.python.org/pep-0257/)** - Python documentation standards

#### Architecture & Data Management
- **[UUIDs vs ULIDs](https://medium.com/@denis.volokh/uuids-vs-ulids-in-python-should-you-make-the-switch-dd029764155f)** - Identifier strategy decisions
- **[Python ULID Library](https://pypi.org/project/python-ulid/)** - Unique identifier implementation
- **[Accessibility Guidelines](https://www.digitala11y.com/infinite-scroll-accessibility-is-it-any-good/)** - UX considerations

---

## Acknowledgements

### Professional Mentorship & Guidance

**Daniel Hamilton** - _Code Institute Mentor_  

I am deeply grateful for Daniel's exceptional mentorship throughout this project. His industry expertise and willingness to share real-world insights have been invaluable to my development as a developer. Daniel's constructive feedback during our discussions and his demonstration of best practices has significantly accelerated my learning. His guidance on security implementations and production-ready development has shaped not just this project, but my understanding of software development standards. I genuinely learn something new from every conversation with Daniel and strive to emulate the practices he demonstrates.

**Marko Tot** - _Code Institute Cohort Facilitator_  

Special thanks to Marko for his additional learning support during weekly standups, particularly with Entity Relationship Diagrams and Django framework concepts. His clear explanations and patient guidance helped solidify my understanding of complex database relationships and Django's architecture. Marko's extra support sessions were invaluable in building the foundation that made this project possible.

### Peer Learning & Community Support

**Code Institute** - _Fellow Students_ 

Heartfelt appreciation to my fellow students and our weekly standup sessions. The collaborative learning environment, shared challenges, and mutual support have been a constant source of motivation and insight. Whether discussing roadblocks (like my memorable 5-hour rollercoaster journey to get Google OAuth working!), celebrating breakthroughs, or learning from each other's unique problem-solving approaches, these sessions have enriched my learning journey immeasurably. The opportunity to share both struggles and successes with peers who truly understand the challenges has been invaluable.


