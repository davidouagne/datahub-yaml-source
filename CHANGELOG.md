# Changelog

## [1.0.0](https://github.com/davidouagne/datahub-yaml-source/compare/v0.14.0...v1.0.0) (2027-01-01)


### ⚠ BREAKING CHANGES

* a recipe that doesn't set fail_on_unresolved_reference now fails on any Document problem, such as an unknown field or an undeclared reference, and on a path entry that can't be used, before it writes anything. To report them and go on, as before, set 'fail_on_unresolved_reference: false' in the config of the source.

### Features

* fail on any Document problem by default ([41be41c](https://github.com/davidouagne/datahub-yaml-source/commit/41be41c11c9d7346c8b42266f950cd81ba4432c0)), refs [#303](https://github.com/davidouagne/datahub-yaml-source/issues/303)

## [0.14.0](https://github.com/davidouagne/datahub-yaml-source/compare/v0.13.1...v0.14.0) (2027-01-01)


### Features

* accept a version on structured property definitions ([be0ab0c](https://github.com/davidouagne/datahub-yaml-source/commit/be0ab0c6445b80913072f8968ebccb80d5c79cf5)), refs [#363](https://github.com/davidouagne/datahub-yaml-source/issues/363)
* build the parameters of an assertion from its operator ([71ae563](https://github.com/davidouagne/datahub-yaml-source/commit/71ae563b75ca5a141a1a83bc1f759bdffb73ffee)), refs [#358](https://github.com/davidouagne/datahub-yaml-source/issues/358)
* check that the server holds what the files describe ([b708b03](https://github.com/davidouagne/datahub-yaml-source/commit/b708b0368daf3927c10d788674450e034faa43eb)), refs [#301](https://github.com/davidouagne/datahub-yaml-source/issues/301)
* check the dates of structured properties ([553e05d](https://github.com/davidouagne/datahub-yaml-source/commit/553e05de07eeae0e66e22bf77ea5b1701c0f5f1d)), refs [#345](https://github.com/davidouagne/datahub-yaml-source/issues/345)
* check the payload of raw aspects ([fdd73e7](https://github.com/davidouagne/datahub-yaml-source/commit/fdd73e7049c93a45f674f4ba6e0a0032f0a88561)), refs [#292](https://github.com/davidouagne/datahub-yaml-source/issues/292)
* leave out of the receipt what a run skips or changes on purpose ([c5478fa](https://github.com/davidouagne/datahub-yaml-source/commit/c5478fa7f75e493f0246f0162a98792cb378ff59)), refs [#302](https://github.com/davidouagne/datahub-yaml-source/issues/302)
* leave out structured properties that their definition doesn't allow ([2ff5021](https://github.com/davidouagne/datahub-yaml-source/commit/2ff5021a16340b0574f4cd2556bf7043da42749e)), refs [#364](https://github.com/davidouagne/datahub-yaml-source/issues/364)
* refuse a value outside the closed lists already documented ([070824b](https://github.com/davidouagne/datahub-yaml-source/commit/070824b54577c3a7b1a3281fc0a2f149a29379fa)), refs [#293](https://github.com/davidouagne/datahub-yaml-source/issues/293)
* refuse a value outside the closed lists owned by DataHub ([37f08e1](https://github.com/davidouagne/datahub-yaml-source/commit/37f08e11463a671fc16873a13965a02875e17b75)), refs [#294](https://github.com/davidouagne/datahub-yaml-source/issues/294)
* refuse allowed values that don't have the type of their property ([9c25317](https://github.com/davidouagne/datahub-yaml-source/commit/9c25317232b6c0e27aa80a851a776d3b7f2819aa)), refs [#362](https://github.com/davidouagne/datahub-yaml-source/issues/362)
* report a column that a dataset declares more than once ([ea99027](https://github.com/davidouagne/datahub-yaml-source/commit/ea99027718d7e545d5bcb25452abe47005c250ac)), refs [#354](https://github.com/davidouagne/datahub-yaml-source/issues/354)
* report the events that DataHub can't tell apart ([d131d5d](https://github.com/davidouagne/datahub-yaml-source/commit/d131d5d54c5e59bad82ea310f89cdea29f63e836)), refs [#347](https://github.com/davidouagne/datahub-yaml-source/issues/347)
* report the fields that an assertion doesn't use ([aa294d0](https://github.com/davidouagne/datahub-yaml-source/commit/aa294d0a979ebbe31ade814bf44c566ddddbb4f9)), refs [#356](https://github.com/davidouagne/datahub-yaml-source/issues/356)
* report the invalid values of structured properties ([7ba4cdd](https://github.com/davidouagne/datahub-yaml-source/commit/7ba4cdd8ece90befb01ce8e1f699591359399168)), refs [#297](https://github.com/davidouagne/datahub-yaml-source/issues/297)
* report the numbers that YAML reads in another base ([cd66ca5](https://github.com/davidouagne/datahub-yaml-source/commit/cd66ca5a60c13017e0868dabbe430a152c10a459)), refs [#361](https://github.com/davidouagne/datahub-yaml-source/issues/361)
* report the property values that YAML rewrites ([efd4d88](https://github.com/davidouagne/datahub-yaml-source/commit/efd4d88b8d57bbf9cc1bc1987a02f98bd5a2d9ba)), refs [#296](https://github.com/davidouagne/datahub-yaml-source/issues/296)
* report the values of frequencies that YAML rewrites ([987dc60](https://github.com/davidouagne/datahub-yaml-source/commit/987dc6022bfb7da5ccd57549ebaf8f107584e7f7)), refs [#362](https://github.com/davidouagne/datahub-yaml-source/issues/362)
* report unknown column types and accept six more ([942cef0](https://github.com/davidouagne/datahub-yaml-source/commit/942cef0758ebc746feb0680ab4ec91ec8c722ee8)), refs [#295](https://github.com/davidouagne/datahub-yaml-source/issues/295)
* report unknown fields at every depth ([8a3a35b](https://github.com/davidouagne/datahub-yaml-source/commit/8a3a35bae7a7e8552eb32d350ecdcf6753e23c94)), refs [#291](https://github.com/davidouagne/datahub-yaml-source/issues/291)
* support fixed intervals in freshness assertions ([593930f](https://github.com/davidouagne/datahub-yaml-source/commit/593930f5450119f459424c43124fd1e3bfd7d86f)), refs [#342](https://github.com/davidouagne/datahub-yaml-source/issues/342)
* validate each aspect while compiling ([d5dfda5](https://github.com/davidouagne/datahub-yaml-source/commit/d5dfda5d7e7099c9bd4165d4bb4986a859e6d5da)), refs [#299](https://github.com/davidouagne/datahub-yaml-source/issues/299)


### Bug Fixes

* compile the same aspects outside a DataHub pipeline ([671491a](https://github.com/davidouagne/datahub-yaml-source/commit/671491a76bab35d8d7d2685b4a9acf769e3ac12d))
* keep the browse path of a dataset in a release run ([831da5b](https://github.com/davidouagne/datahub-yaml-source/commit/831da5b1dac8721e7696fe9e62b880f7ebe6d2eb)), refs [#365](https://github.com/davidouagne/datahub-yaml-source/issues/365)
* refuse the numbers that DataHub rejects, NaN and infinity ([067e27d](https://github.com/davidouagne/datahub-yaml-source/commit/067e27d116fe2315b3f315c2a870f1791bf49e59)), refs [#350](https://github.com/davidouagne/datahub-yaml-source/issues/350)
* report a logical dataset declared by several documents ([09214c0](https://github.com/davidouagne/datahub-yaml-source/commit/09214c05ac90e8386bc46b4921a7dc17d17c305c))
* show a too long integer the same way on every Python version ([e30a504](https://github.com/davidouagne/datahub-yaml-source/commit/e30a5045f30d8b79e3fd06c28ab122dd39344360))

## [0.13.1](https://github.com/davidouagne/datahub-yaml-source/compare/v0.13.0...v0.13.1) (2026-12-27)


### Bug Fixes

* accept acryl-datahub 1.7.0.11 or newer again ([c050caf](https://github.com/davidouagne/datahub-yaml-source/commit/c050caf36d7600bdf9ee86ec3dc13b0d62a2a46b)), refs [#314](https://github.com/davidouagne/datahub-yaml-source/issues/314)
* stop a failed document aborting the run with acryl-datahub 1.9.0.8 (affects v0.13.0) ([c60fb0b](https://github.com/davidouagne/datahub-yaml-source/commit/c60fb0b5d1db7d807e4647bb892e9934705b00ea)), refs [#314](https://github.com/davidouagne/datahub-yaml-source/issues/314)

## [0.13.0](https://github.com/davidouagne/datahub-yaml-source/compare/v0.12.0...v0.13.0) (2026-12-24)


### ⚠ BREAKING CHANGES

* acryl-datahub 1.9.0.7 or newer is now required. The supported DataHub servers don't change: 1.7.x to 1.10.x.

### Features

* warn about each path entry that holds no YAML files ([4155af9](https://github.com/davidouagne/datahub-yaml-source/commit/4155af95f5fda98e9423710c0abafd5c5c8dd96f)), refs [#280](https://github.com/davidouagne/datahub-yaml-source/issues/280)


### Bug Fixes

* accept the URN of a declared entity as a reference to it ([d1e3c30](https://github.com/davidouagne/datahub-yaml-source/commit/d1e3c30820e0c3bb4c7efc069c00c4536cbe14fc)), refs [#249](https://github.com/davidouagne/datahub-yaml-source/issues/249)
* check the tags of a container and emit their proper URNs ([659d5da](https://github.com/davidouagne/datahub-yaml-source/commit/659d5da9bcf3d124a4f4670eced671d57f5a0e4e)), refs [#258](https://github.com/davidouagne/datahub-yaml-source/issues/258)
* emit nothing for a document that fails to build ([1cff3b5](https://github.com/davidouagne/datahub-yaml-source/commit/1cff3b525d9c0147aee9033f39401d7c0b49c523)), refs [#250](https://github.com/davidouagne/datahub-yaml-source/issues/250)
* fail only the document that emits a malformed URN, not the whole run ([6ed5956](https://github.com/davidouagne/datahub-yaml-source/commit/6ed595690c388328497ddb8bfb4ee4cd4d662408)), refs [#274](https://github.com/davidouagne/datahub-yaml-source/issues/274)
* fail only the document whose name is malformed, not the whole run ([bb26304](https://github.com/davidouagne/datahub-yaml-source/commit/bb2630492b99cc2c7c5bbaea86303823ae097ede)), refs [#267](https://github.com/davidouagne/datahub-yaml-source/issues/267) [#270](https://github.com/davidouagne/datahub-yaml-source/issues/270)
* keep entities from stale removal when a document fails ([6e3848f](https://github.com/davidouagne/datahub-yaml-source/commit/6e3848faeb17c2b13f288fd4526e7a4f426d0c95)), refs [#257](https://github.com/davidouagne/datahub-yaml-source/issues/257)
* let a dashboard reference a chart or dashboard with an instance ([4ee751e](https://github.com/davidouagne/datahub-yaml-source/commit/4ee751effc35e99d4149aaccff152886a638d64f)), refs [#271](https://github.com/davidouagne/datahub-yaml-source/issues/271)
* report a kind that is a list or a mapping, not abort the run ([94d54ae](https://github.com/davidouagne/datahub-yaml-source/commit/94d54ae928f9da767ff373685cf9e3e8492bc06a)), refs [#285](https://github.com/davidouagne/datahub-yaml-source/issues/285)
* report a YAML value that can't be built, not abort the run ([ac4275e](https://github.com/davidouagne/datahub-yaml-source/commit/ac4275e42d587a3bec2201b9ae98e1fc9fd8dfb6)), refs [#287](https://github.com/davidouagne/datahub-yaml-source/issues/287)
* report an S3 path entry whose prefix matches nothing ([633bd49](https://github.com/davidouagne/datahub-yaml-source/commit/633bd49bcc2d884cb940091e3b4eba91e03a0eee)), refs [#278](https://github.com/davidouagne/datahub-yaml-source/issues/278)
* report entities declared by several documents and emit them all ([5a0561b](https://github.com/davidouagne/datahub-yaml-source/commit/5a0561b36339a9f8b154c47a894359f6b3cf8ef8)), refs [#256](https://github.com/davidouagne/datahub-yaml-source/issues/256)
* report every unusable path entry as a failure of that entry ([5dd873d](https://github.com/davidouagne/datahub-yaml-source/commit/5dd873d4f0e3c826fb44003addadec3c7132e8f4)), refs [#254](https://github.com/davidouagne/datahub-yaml-source/issues/254)
* stop reporting a Document problem as a git clone failure ([528db5a](https://github.com/davidouagne/datahub-yaml-source/commit/528db5ae014aa323b90c869a65059c1959088d7c)), refs [#252](https://github.com/davidouagne/datahub-yaml-source/issues/252)
* treat a preview as a run that writes ([92eaa19](https://github.com/davidouagne/datahub-yaml-source/commit/92eaa1984d9bb1d33573e08f8661c22485acf56a)), refs [#255](https://github.com/davidouagne/datahub-yaml-source/issues/255)


### Dependencies

* Bump the prod-minor group with 2 updates ([e8a251c](https://github.com/davidouagne/datahub-yaml-source/commit/e8a251c86407444cff5477a02a8857a0d79d5335))


### Build System

* Bump the dev-dependencies group with 2 updates ([5469b83](https://github.com/davidouagne/datahub-yaml-source/commit/5469b8333901374d11c9614405028fa36bb1e523))
* require acryl-datahub 1.9.0.7 or newer ([e7b2ed8](https://github.com/davidouagne/datahub-yaml-source/commit/e7b2ed8d3a910c5db8577784a4681b285e0a634c))

## [0.12.0](https://github.com/davidouagne/datahub-yaml-source/compare/v0.11.0...v0.12.0) (2026-12-23)


### ⚠ BREAKING CHANGES

* metadata kept in a hidden directory is no longer read unless path lists that directory. With stateful ingestion on, its entities would otherwise be removed as stale.

### Features

* skip hidden files and directories when scanning a tree ([d4e770d](https://github.com/davidouagne/datahub-yaml-source/commit/d4e770ddbcb407dcd10104e092705c07ea362619)), refs [#246](https://github.com/davidouagne/datahub-yaml-source/issues/246)

## [0.11.0](https://github.com/davidouagne/datahub-yaml-source/compare/v0.10.0...v0.11.0) (2026-12-23)


### Features

* add external_datasets to report the other undeclared datasets ([dc91f13](https://github.com/davidouagne/datahub-yaml-source/commit/dc91f130740b38f91b9cb43b9fb6b8588aaf45b7)), refs [#241](https://github.com/davidouagne/datahub-yaml-source/issues/241)
* warn about duplicate YAML keys ([815d56a](https://github.com/davidouagne/datahub-yaml-source/commit/815d56ae26e77dc982a35fb7df22d80af6aff5bb)), refs [#239](https://github.com/davidouagne/datahub-yaml-source/issues/239)
* warn about unknown columns and undeclared foreign key datasets ([558c3f3](https://github.com/davidouagne/datahub-yaml-source/commit/558c3f33de56c9d4060fd356872c54cf50410ce2)), refs [#240](https://github.com/davidouagne/datahub-yaml-source/issues/240)

## [0.10.0](https://github.com/davidouagne/datahub-yaml-source/compare/v0.9.0...v0.10.0) (2026-12-21)


### Features

* support DataHub 1.10 servers ([acd0630](https://github.com/davidouagne/datahub-yaml-source/commit/acd063047cb54f7128b887eae924aa99581e4a20)), refs [#232](https://github.com/davidouagne/datahub-yaml-source/issues/232)
* support Python 3.13 ([bb837a0](https://github.com/davidouagne/datahub-yaml-source/commit/bb837a05e7d32bdc9502ff75014611b3233a0067)), refs [#233](https://github.com/davidouagne/datahub-yaml-source/issues/233)


### Dependencies

* Bump acryl-datahub from 1.9.0.6 to 1.9.0.7 ([bf74820](https://github.com/davidouagne/datahub-yaml-source/commit/bf748203d567b1c15668175efa89ba6c68976343))


### Documentation

* explain client bumps inside the supported range ([aa21487](https://github.com/davidouagne/datahub-yaml-source/commit/aa214870e58f1989cbd58fe179a826276ee30284)), refs [#232](https://github.com/davidouagne/datahub-yaml-source/issues/232)


### Build System

* Bump boto3 from 1.45.3 to 1.45.4 in the dev-dependencies group ([aef3846](https://github.com/davidouagne/datahub-yaml-source/commit/aef3846527bb3ea2146e8f7d3a97a3941dcbcb18))

## [0.9.0](https://github.com/davidouagne/datahub-yaml-source/compare/v0.8.1...v0.9.0) (2026-12-21)


### Features

* run the Version check through the sink's default mode ([769c91b](https://github.com/davidouagne/datahub-yaml-source/commit/769c91bd70f402834ee21e3af7d1dbd32a46657a)), refs [#204](https://github.com/davidouagne/datahub-yaml-source/issues/204)
* wait for structured property definitions before their assignments ([4021439](https://github.com/davidouagne/datahub-yaml-source/commit/4021439e0b16170034dcb552249b48169b995f5c)), refs [#218](https://github.com/davidouagne/datahub-yaml-source/issues/218)
* wait for the schemas before emitting logicalParent ([3fb6518](https://github.com/davidouagne/datahub-yaml-source/commit/3fb6518546d65699a781efcad5021c1c397d4501)), refs [#203](https://github.com/davidouagne/datahub-yaml-source/issues/203)
* warn when column logicalParent go through an asynchronous sink ([800d844](https://github.com/davidouagne/datahub-yaml-source/commit/800d8445a0e8da2e7303b535978b81c8ecb34a99)), refs [#201](https://github.com/davidouagne/datahub-yaml-source/issues/201)


### Bug Fixes

* emit chart lineage as inputEdges on every SDK version ([d3636b5](https://github.com/davidouagne/datahub-yaml-source/commit/d3636b505ed4d70bc1148562ba5d6ca5e92f863d))
* make fail_on_unresolved_reference fail on Document problems ([d9d61c5](https://github.com/davidouagne/datahub-yaml-source/commit/d9d61c57100de0baee76e05262ab42d6a0b81a63)), refs [#216](https://github.com/davidouagne/datahub-yaml-source/issues/216)
* skip a column logicalParent whose target column isn't declared ([41da2b8](https://github.com/davidouagne/datahub-yaml-source/commit/41da2b86ee08f0c0a5165def622c3959586d3cb3)), refs [#202](https://github.com/davidouagne/datahub-yaml-source/issues/202)


### Dependencies

* Bump acryl-datahub from 1.9.0.4 to 1.9.0.6 ([359fde9](https://github.com/davidouagne/datahub-yaml-source/commit/359fde9744491a82c28ee86e4360a8f4d1b2f9f5))
* Bump the prod-minor group with 5 updates ([17a3e33](https://github.com/davidouagne/datahub-yaml-source/commit/17a3e33a1e21bddd7330fdefc4872fa5785d1e8e))
* Bump the prod-patch group with 5 updates ([ba1fd5e](https://github.com/davidouagne/datahub-yaml-source/commit/ba1fd5e8ea0fbb8438eb70e723b258b99d9d7091))


### Documentation

* broaden the schema wait to structured property assignments (ADR-0009) ([632f1ed](https://github.com/davidouagne/datahub-yaml-source/commit/632f1ed7ee57d1506578aade91405b10c757e845)), refs [#218](https://github.com/davidouagne/datahub-yaml-source/issues/218)
* define Document problem in the glossary ([#216](https://github.com/davidouagne/datahub-yaml-source/issues/216)) ([5220473](https://github.com/davidouagne/datahub-yaml-source/commit/522047360bb543d74be9197c0d5e227e68286e31))
* record the schema wait before logical parents (ADR-0009) ([dd6f7c3](https://github.com/davidouagne/datahub-yaml-source/commit/dd6f7c32258a8c1bf1f5a85b7cf2b7401a09ee30)), refs [#203](https://github.com/davidouagne/datahub-yaml-source/issues/203)
* research GMS batch validation against persisted state ([#205](https://github.com/davidouagne/datahub-yaml-source/issues/205)) ([6c89980](https://github.com/davidouagne/datahub-yaml-source/commit/6c899802781afe0d616554911896a914300cb106))
* run the Version check through the default sink mode (ADR-0007) ([a4a4b19](https://github.com/davidouagne/datahub-yaml-source/commit/a4a4b19ed6245e71932d906e3a74345f2e7eb1b7)), refs [#204](https://github.com/davidouagne/datahub-yaml-source/issues/204)


### Build System

* Bump the dev-dependencies group with 5 updates ([d995f39](https://github.com/davidouagne/datahub-yaml-source/commit/d995f39f159b1f326b7627fde7d1a9cccb4bdbd1))

## [0.8.1](https://github.com/davidouagne/datahub-yaml-source/compare/v0.8.0...v0.8.1) (2026-12-15)


### Bug Fixes

* repair and stop rewriting settled versions on a release run again ([b82a445](https://github.com/davidouagne/datahub-yaml-source/commit/b82a445c970872affa28bddc6fae9504f383a44c))

## [0.8.0](https://github.com/davidouagne/datahub-yaml-source/compare/v0.7.0...v0.8.0) (2026-12-15)


### Features

* freeze dataset versions on a release run ([9fe3947](https://github.com/davidouagne/datahub-yaml-source/commit/9fe3947e5a62f61a8036b53ce740428dc24c05b1))
* require an ordered sink and hide every frozen column on release runs ([27ca2c7](https://github.com/davidouagne/datahub-yaml-source/commit/27ca2c79cde4e24e562040d74059e25dd36e752b))

## [0.7.0](https://github.com/davidouagne/datahub-yaml-source/compare/v0.6.1...v0.7.0) (2026-12-14)


### Features

* fail fast when the GMS token is rejected ([5201365](https://github.com/davidouagne/datahub-yaml-source/commit/5201365f0e1cfd8e5760c8fc2e943ecd25d9ffee)), refs [#197](https://github.com/davidouagne/datahub-yaml-source/issues/197)

## [0.6.1](https://github.com/davidouagne/datahub-yaml-source/compare/v0.6.0...v0.6.1) (2026-12-14)


### Dependencies

* Bump acryl-datahub from 1.9.0.3 to 1.9.0.4 ([8c7498b](https://github.com/davidouagne/datahub-yaml-source/commit/8c7498b6ab652e78afabe71190fa6ff6b7455887))
* Bump python-utils from 4.2.2 to 5.0.0 ([3f9ba18](https://github.com/davidouagne/datahub-yaml-source/commit/3f9ba1865ce32f9103126982249cb1689cae7d1e))
* Bump sentry-sdk from 2.77.0 to 2.78.0 ([d89b014](https://github.com/davidouagne/datahub-yaml-source/commit/d89b01469f13f0fa8751dbd7632581f86ddb7acd))
* Bump the prod-minor group with 4 updates ([4a63de4](https://github.com/davidouagne/datahub-yaml-source/commit/4a63de41233f1c2cbc4b3cebb105fd0b56d48378))
* Bump the prod-patch group with 4 updates ([c06d03f](https://github.com/davidouagne/datahub-yaml-source/commit/c06d03f7a9a8a8a383ed0d236a98899795512f0d))


### Build System

* Bump the dev-dependencies group with 3 updates ([ba72c25](https://github.com/davidouagne/datahub-yaml-source/commit/ba72c257364a336bb2cc190a4ada1cb73085889f))

## [0.6.0](https://github.com/davidouagne/datahub-yaml-source/compare/v0.5.2...v0.6.0) (2026-12-12)


### Features

* declare a dataset's logical parent ([#187](https://github.com/davidouagne/datahub-yaml-source/issues/187)) ([fb63ce5](https://github.com/davidouagne/datahub-yaml-source/commit/fb63ce5077ff36b92bf734f3278a44da37e98a81))

## [0.5.2](https://github.com/davidouagne/datahub-yaml-source/compare/v0.5.1...v0.5.2) (2026-12-07)


### Bug Fixes

* always upsert metricRelationships, whatever the SDK version ([b927b6d](https://github.com/davidouagne/datahub-yaml-source/commit/b927b6d44efc5a119d72665d2dccd4faea2f17e6))


### Dependencies

* Bump acryl-datahub from 1.9.0.2 to 1.9.0.3 ([c3a190c](https://github.com/davidouagne/datahub-yaml-source/commit/c3a190c8d3e6cf1224bf3c2a0451a0e5c9a61c1f))
* Bump the prod-minor group with 4 updates ([44e06dc](https://github.com/davidouagne/datahub-yaml-source/commit/44e06dc971987fefac183275f83319d208ddf2d2))
* Bump the prod-patch group across 1 directory with 2 updates ([11e2aeb](https://github.com/davidouagne/datahub-yaml-source/commit/11e2aeb7f2a8700578d5966e112e248db25d67d9))


### Build System

* Bump boto3 from 1.44.12 to 1.44.18 in the dev-dependencies group ([fd26d11](https://github.com/davidouagne/datahub-yaml-source/commit/fd26d1118896aced8666de6a484fbe9ccd7b0b13))

## [0.5.1](https://github.com/davidouagne/datahub-yaml-source/compare/v0.5.0...v0.5.1) (2026-11-30)


### Dependencies

* Bump acryl-datahub from 1.9.0 to 1.9.0.2 ([f25758e](https://github.com/davidouagne/datahub-yaml-source/commit/f25758e9fb3f8be12d55cb5b2c2661d3eec53a1d))
* Bump coverage from 7.17.3 to 7.17.4 in the prod-patch group ([3b47da5](https://github.com/davidouagne/datahub-yaml-source/commit/3b47da5fb94e94f747fa0d3aa9f46d79d2148c63))
* Bump sentry-sdk from 2.75.0 to 2.77.0 ([fefba85](https://github.com/davidouagne/datahub-yaml-source/commit/fefba854c6f646e13679b32ff4355e41d8cf173c))
* Bump the prod-minor group across 1 directory with 6 updates ([688b7bb](https://github.com/davidouagne/datahub-yaml-source/commit/688b7bb12a1cb6ea44d0373d3ea91bbd5a29a04f))
* Bump the prod-minor group with 2 updates ([968d374](https://github.com/davidouagne/datahub-yaml-source/commit/968d3747cb8c7aeddd31498acfed175a4ca47b33))
* Bump the prod-patch group across 1 directory with 3 updates ([5e6e416](https://github.com/davidouagne/datahub-yaml-source/commit/5e6e416e069730be30c96d0feee4d7540ef82ed0))


### Build System

* Bump the dev-dependencies group with 2 updates ([704a364](https://github.com/davidouagne/datahub-yaml-source/commit/704a36427e94cd1125bcb624cb804b559c5ea376))

## [0.5.0](https://github.com/davidouagne/datahub-yaml-source/compare/v0.4.2...v0.5.0) (2026-11-23)


### Features

* support DataHub 1.8 servers ([9be4195](https://github.com/davidouagne/datahub-yaml-source/commit/9be41951148d18d6e27e1b3a14b48a3198bf12b1)), closes [#168](https://github.com/davidouagne/datahub-yaml-source/issues/168)
* support DataHub 1.9 servers ([7f5cc3b](https://github.com/davidouagne/datahub-yaml-source/commit/7f5cc3b8066204bcbcd1378cac9bc7b308207fa4)), closes [#169](https://github.com/davidouagne/datahub-yaml-source/issues/169)


### Dependencies

* Bump the prod-patch group across 1 directory with 6 updates ([842d431](https://github.com/davidouagne/datahub-yaml-source/commit/842d4316e287cf2304ce33984e3e270165a0a04a))


### Documentation

* align range wording and stale references after the 1.9 widening ([30f6b89](https://github.com/davidouagne/datahub-yaml-source/commit/30f6b89bead5a2853e441c9d541c4a849db4469c)), closes [#139](https://github.com/davidouagne/datahub-yaml-source/issues/139)


### Build System

* Bump the dev-dependencies group with 3 updates ([fb1265a](https://github.com/davidouagne/datahub-yaml-source/commit/fb1265a9313b6eae3c81bcb9bb9b2bee87fea790))

## [0.4.2](https://github.com/davidouagne/datahub-yaml-source/compare/v0.4.1...v0.4.2) (2026-11-16)


### Dependencies

* Bump acryl-datahub from 1.7.0.19 to 1.7.0.20 ([945e3b0](https://github.com/davidouagne/datahub-yaml-source/commit/945e3b0b01574d726c7f96bc730ee2a37b7d7258))
* Bump the prod-minor group across 1 directory with 3 updates ([93a4112](https://github.com/davidouagne/datahub-yaml-source/commit/93a4112bcf1eec0d418bdaf19ede1f2a7229ff9b))
* Bump the prod-patch group with 4 updates ([d764a45](https://github.com/davidouagne/datahub-yaml-source/commit/d764a45c6d31672af33b508e70eff75db0a550f7))


### Build System

* Bump the dev-dependencies group with 3 updates ([f5a25ce](https://github.com/davidouagne/datahub-yaml-source/commit/f5a25ce8230050c6ccb0b253d9ad14e24887133a))

## [0.4.1](https://github.com/davidouagne/datahub-yaml-source/compare/v0.4.0...v0.4.1) (2026-11-09)


### Dependencies

* Bump the prod-minor group with 7 updates ([910323c](https://github.com/davidouagne/datahub-yaml-source/commit/910323c3c8f0e187ad3b8a0158b20f9c1da92599))
* Bump the prod-patch group across 1 directory with 6 updates ([606942d](https://github.com/davidouagne/datahub-yaml-source/commit/606942d0bad5f1b761450ccb9faaaa1425ad6989))


### Build System

* Bump the dev-dependencies group with 3 updates ([9b6e058](https://github.com/davidouagne/datahub-yaml-source/commit/9b6e058966326703dd799896647d0b470d6c1185))

## [0.4.0](https://github.com/davidouagne/datahub-yaml-source/compare/v0.3.1...v0.4.0) (2026-11-06)


### Features

* skip what an older supported DataHub server can't accept ([6702547](https://github.com/davidouagne/datahub-yaml-source/commit/6702547d1d7b3ec50792a3ff686cd8dd41e61f2f)), closes [#142](https://github.com/davidouagne/datahub-yaml-source/issues/142)
* warn when the DataHub server is outside the supported range ([4ee041e](https://github.com/davidouagne/datahub-yaml-source/commit/4ee041ee9213d3c47c42ac6fa752f43b739e1e4f)), closes [#141](https://github.com/davidouagne/datahub-yaml-source/issues/141)


### Bug Fixes

* link ML features and primary keys to datasets, not columns ([fa5c5f1](https://github.com/davidouagne/datahub-yaml-source/commit/fa5c5f1d1021a129e540fb3f336b6e2040a5e3a2))
* stop emitting SERVICE properties DataHub 1.7 silently drops ([18df991](https://github.com/davidouagne/datahub-yaml-source/commit/18df99151b64c10bb577da588f8159773a40f7d6))


### Documentation

* add ADR-0007 DataHub version support policy ([9ed415b](https://github.com/davidouagne/datahub-yaml-source/commit/9ed415b81fd9a3fdcf6b703297f3feab5bf63e86))
* align ADR-0007 and the CI docs with the lowest leg ([f157b49](https://github.com/davidouagne/datahub-yaml-source/commit/f157b49307ec3600201c3e9c17198c87ecebe497))
* document the supported DataHub versions ([ca7bd26](https://github.com/davidouagne/datahub-yaml-source/commit/ca7bd26f646dd4e4bacec0ce17e4424c0fdd275c)), closes [#143](https://github.com/davidouagne/datahub-yaml-source/issues/143) [#146](https://github.com/davidouagne/datahub-yaml-source/issues/146)
* document the Version check and the range-widening procedure ([7d94b19](https://github.com/davidouagne/datahub-yaml-source/commit/7d94b194ff6a870c1adcffcacf61f025c8c7e60f)), closes [#145](https://github.com/davidouagne/datahub-yaml-source/issues/145)


### Build System

* raise the acryl-datahub floor to 1.7.0.11 ([49e7763](https://github.com/davidouagne/datahub-yaml-source/commit/49e77630f1b3558a95fb44f6a4e1081c55d37c64))


### Continuous Integration

* test direct dependencies at their declared floors ([3e82c9d](https://github.com/davidouagne/datahub-yaml-source/commit/3e82c9dd030756a275b8f5dd9e30a0e09a2740fc)), closes [#140](https://github.com/davidouagne/datahub-yaml-source/issues/140)

## [0.3.1](https://github.com/davidouagne/datahub-yaml-source/compare/v0.3.0...v0.3.1) (2026-11-02)


### Dependencies

* bump acryl-datahub from 1.7.0.17 to 1.7.0.19 ([66a8337](https://github.com/davidouagne/datahub-yaml-source/commit/66a8337cf5ed05e3156035c927df755756ba2fe2))
* bump certifi from 2026.10.19 to 2026.10.23 in the prod-patch group ([5dd8c1b](https://github.com/davidouagne/datahub-yaml-source/commit/5dd8c1b162166478a2dd5b9469d7962a8d0dea8a))
* bump the prod-minor group with 2 updates ([cce00ae](https://github.com/davidouagne/datahub-yaml-source/commit/cce00ae431467c7752475129cc7efaa762f18df9))
* bump the prod-patch group across 1 directory with 5 updates ([46ef4b4](https://github.com/davidouagne/datahub-yaml-source/commit/46ef4b4db613005923c8d5a0ad3cae0fc68985f2))


### Build System

* bump the dev-dependencies group with 5 updates ([ff0db30](https://github.com/davidouagne/datahub-yaml-source/commit/ff0db3003e5930ab87bebd362859052f4603ef91))

## [0.3.0](https://github.com/davidouagne/datahub-yaml-source/compare/v0.2.8...v0.3.0) (2026-10-26)


### ⚠ BREAKING CHANGES

* Python 3.10 is no longer supported; the minimum is 3.11.

### Dependencies

* bump acryl-datahub from 1.7.0.14 to 1.7.0.17 ([0dc2d9d](https://github.com/davidouagne/datahub-yaml-source/commit/0dc2d9d07983458c38fec7e83f93a70d998362c0))
* bump multidict from 6.9.1 to 7.1.0 ([b9e9e29](https://github.com/davidouagne/datahub-yaml-source/commit/b9e9e29ff72fcf89da8c6e5d84a533ebcba02969))
* bump the prod-minor group across 1 directory with 6 updates ([3f62a1e](https://github.com/davidouagne/datahub-yaml-source/commit/3f62a1ec6cd8903bb2e8d5e1dc82d9fb1a9bab52))
* Bump the prod-patch group with 5 updates ([21ba4df](https://github.com/davidouagne/datahub-yaml-source/commit/21ba4dfd66c61a96c493601f0b56959dab1a3947))


### Build System

* Bump the dev-dependencies group with 2 updates ([848d313](https://github.com/davidouagne/datahub-yaml-source/commit/848d313a3e89c70760c894296f246bc1e26b3efb))
* **deps:** Bump certifi from 2026.7.22 to 2026.10.19 ([7f7a314](https://github.com/davidouagne/datahub-yaml-source/commit/7f7a3147092ddd1ea89e28374b715b4d01ca665c))
* drop Python 3.10 to take filelock security fixes ([941a7eb](https://github.com/davidouagne/datahub-yaml-source/commit/941a7ebadae8edebd259c97711a0a78757d66126)), closes [#111](https://github.com/davidouagne/datahub-yaml-source/issues/111)


### Continuous Integration

* align Dependabot auto-merge and prefixes with the exporter repo ([9aeb1c7](https://github.com/davidouagne/datahub-yaml-source/commit/9aeb1c7547550353e8470b8f15b70176f54c6488))

## [0.2.8](https://github.com/davidouagne/datahub-yaml-source/compare/v0.2.7...v0.2.8) (2026-10-19)


### Build System

* **deps-dev:** Bump the dev-dependencies group with 3 updates ([4c1a6fa](https://github.com/davidouagne/datahub-yaml-source/commit/4c1a6fa9e24b0fb153a7a74333e7f7d9eff3957a))
* **deps:** Bump the prod-minor group with 5 updates ([b6329d9](https://github.com/davidouagne/datahub-yaml-source/commit/b6329d963c71191e36a68067144be06dae07144e))
* **deps:** Bump the prod-patch group with 5 updates ([e55b747](https://github.com/davidouagne/datahub-yaml-source/commit/e55b747555afa3a9fec63279f43d07b38a09eff1))


### Continuous Integration

* split Dependabot prod group into patch and minor ([ac63627](https://github.com/davidouagne/datahub-yaml-source/commit/ac6362730bb1b9473544a5e581064c968e622a20))

## [0.2.7](https://github.com/davidouagne/datahub-yaml-source/compare/v0.2.6...v0.2.7) (2026-10-13)


### Build System

* **deps-dev:** Bump the dev-dependencies group with 2 updates ([3fbefc9](https://github.com/davidouagne/datahub-yaml-source/commit/3fbefc9cb689c7816a1a50c2fc4de2ef410d911e))
* **deps:** Bump filelock from 3.32.6 to 4.1.0 ([c644909](https://github.com/davidouagne/datahub-yaml-source/commit/c6449092634022b84ce2610ba0b38d2a4a75fdf5))
* **deps:** Bump the prod-minor-patch group across 1 directory with 17 updates ([2898aa9](https://github.com/davidouagne/datahub-yaml-source/commit/2898aa9b73ee1c720ce44036db4d952ee07513dd))

## [0.2.6](https://github.com/davidouagne/datahub-yaml-source/compare/v0.2.5...v0.2.6) (2026-10-13)


### Build System

* **deps:** bump multidict from 6.8.0 to 6.9.1 ([e7255ce](https://github.com/davidouagne/datahub-yaml-source/commit/e7255ceba36f799e78121e84325235d593b3df81)), closes [#96](https://github.com/davidouagne/datahub-yaml-source/issues/96)


### Continuous Integration

* let Dependabot version updates cover transitive uv dependencies ([dfe8d81](https://github.com/davidouagne/datahub-yaml-source/commit/dfe8d818eda7cf3901ef1b9513b4b1c93e0c49b9)), closes [#96](https://github.com/davidouagne/datahub-yaml-source/issues/96)

## [0.2.5](https://github.com/davidouagne/datahub-yaml-source/compare/v0.2.4...v0.2.5) (2026-10-05)


### Documentation

* record rebase merge and Dependabot security updates in the standard ([e1ac33f](https://github.com/davidouagne/datahub-yaml-source/commit/e1ac33f1f2ee4dba5194142ed22a9e4785046041))


### Build System

* **deps-dev:** Bump the dev-dependencies group with 4 updates ([118567a](https://github.com/davidouagne/datahub-yaml-source/commit/118567ace5e7af919924fa61a837d6a9e75d9493))
* **deps:** Bump acryl-datahub from 1.7.0.13 to 1.7.0.14 ([479b4ed](https://github.com/davidouagne/datahub-yaml-source/commit/479b4ed3eecd89f9072d5532fbfc48d606a47b1d))
* **deps:** bump urllib3 from 2.7.0 to 2.8.0 ([5ebd3c0](https://github.com/davidouagne/datahub-yaml-source/commit/5ebd3c04ed41057babad9f23d83119b5707a49e2)), closes [#90](https://github.com/davidouagne/datahub-yaml-source/issues/90)


### Continuous Integration

* clarify deduplication wording in the audit issue ([3706c0f](https://github.com/davidouagne/datahub-yaml-source/commit/3706c0f98e21189185166d58ecfd23ce29f2590f))
* enable Dependabot auto-merge with a PAT so merges trigger release-please ([6f475ac](https://github.com/davidouagne/datahub-yaml-source/commit/6f475ac793f8e7adb14d053924fd63649c325602))
* switch to rebase merge only and drop the pr-title check ([e848589](https://github.com/davidouagne/datahub-yaml-source/commit/e8485897e27ca8e2e60a231b86fbd890dfdafafc))

## [0.2.4](https://github.com/davidouagne/datahub-yaml-source/compare/v0.2.3...v0.2.4) (2026-09-20)


### Documentation

* align CI/CD docs with the main branch ruleset ([46408cb](https://github.com/davidouagne/datahub-yaml-source/commit/46408cb224cad69e6d98b4ce0fd1167838369f95))
* align CI/CD docs with the main branch ruleset ([3a0bd72](https://github.com/davidouagne/datahub-yaml-source/commit/3a0bd72a618ecb9e6da4d44d702995d3bb0d3a7e))

## [0.2.3](https://github.com/davidouagne/datahub-yaml-source/compare/v0.2.2...v0.2.3) (2026-09-17)


### Bug Fixes

* exact host match for URL sanitization + PyPI badge fix ([24df151](https://github.com/davidouagne/datahub-yaml-source/commit/24df151a160048ac521fda690a022d322583430e))
* use .svg PyPI badge URL so version updates render ([4ea7b4d](https://github.com/davidouagne/datahub-yaml-source/commit/4ea7b4d65ebb1737dc58149d5ab99ceba45070bc))

## [0.2.2](https://github.com/davidouagne/datahub-yaml-source/compare/v0.2.1...v0.2.2) (2026-09-17)


### Bug Fixes

* use exact host match instead of URL substring check ([8a14c63](https://github.com/davidouagne/datahub-yaml-source/commit/8a14c63f1086d67319a6ee5ebc3fe9da74c9d721))
* use exact host match instead of URL substring check ([5032b4b](https://github.com/davidouagne/datahub-yaml-source/commit/5032b4b97f5afb2216f2fa7ddd5be806b0ff50ef))

## [0.2.1](https://github.com/davidouagne/datahub-yaml-source/compare/v0.2.0...v0.2.1) (2026-09-17)


### Continuous Integration

* sign off release-please's own release commits ([5a3bbd5](https://github.com/davidouagne/datahub-yaml-source/commit/5a3bbd59993d0dbd163bf8d28018e60ebc45a4d0))
* sign off release-please's own release commits ([8a1f786](https://github.com/davidouagne/datahub-yaml-source/commit/8a1f78645f1a6b242c55c3a712521fc759bd3f3c))

## [0.2.0](https://github.com/davidouagne/datahub-yaml-source/compare/v0.1.0...v0.2.0) (2026-09-17)


### Documentation

* add Codecov badge to the README badge row ([75d8bb8](https://github.com/davidouagne/datahub-yaml-source/commit/75d8bb86dcdd3331e977830b3f0819f3680a8272))
* add Codecov badge to the README badge row ([61f40c6](https://github.com/davidouagne/datahub-yaml-source/commit/61f40c6d4a1c8130d7a66a6926af3671e09906a0))
* add Codecov coverage-reporting spec; amend CI spec ([697a4ac](https://github.com/davidouagne/datahub-yaml-source/commit/697a4aced075b19fc235f1960a9b1ab9f9fa636a))
* add SECURITY.md and PR template ([a7dad5f](https://github.com/davidouagne/datahub-yaml-source/commit/a7dad5f2df9920df21b716997b0e2cc10db0d9b8))
* add SECURITY.md and PR template ([a8cc48a](https://github.com/davidouagne/datahub-yaml-source/commit/a8cc48a09b763b2b3982be6ea594e122609fb632))
* Codecov coverage-reporting spec (+ CI spec amendment) ([8b9fbb8](https://github.com/davidouagne/datahub-yaml-source/commit/8b9fbb8aa32965f5fb42bbb4293e986e3be60174))
* publish the finalized CI/CD, security, and quality standard ([53959a7](https://github.com/davidouagne/datahub-yaml-source/commit/53959a7051bf0428d4ca9621fdb87ca1ab6c8b52))
* publish the finalized CI/CD, security, and quality standard ([4c12594](https://github.com/davidouagne/datahub-yaml-source/commit/4c12594df179af3d3f2f1b909827835830cc71bf)), closes [#59](https://github.com/davidouagne/datahub-yaml-source/issues/59)
* record ADR for the forced v0.2.0 checkpoint release ([f07b575](https://github.com/davidouagne/datahub-yaml-source/commit/f07b575ab6f65a31f5c69625e46adb8dbe37c0a2))
* record CI/CD comparison research, ADRs, and triage label setup ([bfb73b1](https://github.com/davidouagne/datahub-yaml-source/commit/bfb73b10eafdbdf2fa844439306c4cfe342f737d))
* record deny-licenses AND-expression gap found during [#57](https://github.com/davidouagne/datahub-yaml-source/issues/57) verification ([cecd769](https://github.com/davidouagne/datahub-yaml-source/commit/cecd76950dac03bf56cd1ed8acbedd075402a123))
* record deny-licenses AND-expression gap found during [#57](https://github.com/davidouagne/datahub-yaml-source/issues/57) verification ([3b3e1da](https://github.com/davidouagne/datahub-yaml-source/commit/3b3e1dada394600db5447d39de1ba01d409e9eb3))
* update dependabot spec cross-references for release-please ([f46b5f1](https://github.com/davidouagne/datahub-yaml-source/commit/f46b5f10419fed3af50fc9551b38e13c55f1f10b))


### Miscellaneous Chores

* checkpoint infra work for v0.2.0 ([02b0d2c](https://github.com/davidouagne/datahub-yaml-source/commit/02b0d2c6e5cb62de31a2c7f3812098ae736d7821))
* checkpoint infra work for v0.2.0 ([c78ddeb](https://github.com/davidouagne/datahub-yaml-source/commit/c78ddeb2ad6e78bf66ef0e5b0742e436b9e8e0d6))
* throwaway commit to verify PR template rendering ([0fce10a](https://github.com/davidouagne/datahub-yaml-source/commit/0fce10a284cb650c430a24b6bf1112716023156c))


### Build System

* adopt mypy --strict and ruff PL/ANN, fix surfaced violations ([649a2b9](https://github.com/davidouagne/datahub-yaml-source/commit/649a2b9c90de39369c8d63c2cbd02ec1dd697da0))
* adopt mypy --strict and ruff PL/ANN, fix surfaced violations ([05ce5fb](https://github.com/davidouagne/datahub-yaml-source/commit/05ce5fbfdcbde7a8d1def24959c4079158ac58c1))
* migrate from pip/setup.py to uv/pyproject.toml ([2716627](https://github.com/davidouagne/datahub-yaml-source/commit/27166274ff7a608f04ed718f7ef3100adc44cee0))
* migrate from pip/setup.py to uv/pyproject.toml ([7dc496f](https://github.com/davidouagne/datahub-yaml-source/commit/7dc496f9d4633fcece191f42c677bf0ecc189ff1))


### Continuous Integration

* add Dependabot auto-merge for low-risk bumps ([29ba7e6](https://github.com/davidouagne/datahub-yaml-source/commit/29ba7e636d19377b6ea2856a89e14f52a2bd1dd1))
* add Dependabot auto-merge for low-risk bumps ([42f00e9](https://github.com/davidouagne/datahub-yaml-source/commit/42f00e9b80a002b57aa6e2d1d9867106a4ba8792))
* add PR-time dependency review with license deny-list ([58bdb47](https://github.com/davidouagne/datahub-yaml-source/commit/58bdb47ae538ce81a2749488e4ff997b2dbc5c50))
* add PR-time dependency review with license deny-list ([cc04005](https://github.com/davidouagne/datahub-yaml-source/commit/cc040051b3c52bc3f064705e6f17c1a36dfdfb95)), closes [#57](https://github.com/davidouagne/datahub-yaml-source/issues/57)
* add weekly pip-audit SCA workflow ([e01d23f](https://github.com/davidouagne/datahub-yaml-source/commit/e01d23f41ba327833ba4609fd46cf5d946bb5704))
* add weekly pip-audit SCA workflow ([c283fbe](https://github.com/davidouagne/datahub-yaml-source/commit/c283fbe40d6d60893696c7a8094fc7b33b4aeedf)), closes [#56](https://github.com/davidouagne/datahub-yaml-source/issues/56)
* align dependabot grouping and repo settings with sibling repo ([f100a3f](https://github.com/davidouagne/datahub-yaml-source/commit/f100a3f2b6241ba59243e5a12a9897f59f1c1f54))
* align dependabot grouping and repo settings with sibling repo ([91345db](https://github.com/davidouagne/datahub-yaml-source/commit/91345dbd3b1ce29c6e65d8713b9778b1b4cf35fa))
* align required checks with sibling repo (lint/typecheck + dco) ([2e7d10a](https://github.com/davidouagne/datahub-yaml-source/commit/2e7d10a4332b0a6f5d960f53b4ede8504558876d))
* align required checks with sibling repo (lint/typecheck + dco) ([08b040a](https://github.com/davidouagne/datahub-yaml-source/commit/08b040ab3a32539ec02f95430199395f1015f468))
* Bump codecov/codecov-action from 5 to 7 ([4f4d5ba](https://github.com/davidouagne/datahub-yaml-source/commit/4f4d5ba3699e56b58097aeba8421e6e9f2a6b5d9))
* Bump codecov/codecov-action from 5 to 7 ([099237a](https://github.com/davidouagne/datahub-yaml-source/commit/099237acc0106881e4fcb1868598a9d1e35e1936))
* enforce Conventional Commits (commitlint + semantic PR title) ([edf1808](https://github.com/davidouagne/datahub-yaml-source/commit/edf1808d7bd44805e3b730b146a1798fba79a002))
* enforce Conventional Commits (commitlint + semantic PR title) ([14ed520](https://github.com/davidouagne/datahub-yaml-source/commit/14ed520b5cb8811866555a6da461f66292a26e39))
* promote dependency-review to a required main status check ([71c851a](https://github.com/davidouagne/datahub-yaml-source/commit/71c851a880c98760ad4f810d3342dec8d223fc25))
* promote dependency-review to a required main status check ([9cb5be2](https://github.com/davidouagne/datahub-yaml-source/commit/9cb5be2b14d01e76d10cdd145ce036e5843f25d5))
* replace tag-triggered release with release-please ([f09383e](https://github.com/davidouagne/datahub-yaml-source/commit/f09383eca54e963491292252f62b3fb5f2a5eb71))
* replace tag-triggered release with release-please ([53d2d57](https://github.com/davidouagne/datahub-yaml-source/commit/53d2d5711f725cf96f80be5e962b1734f7a58b6b)), closes [#58](https://github.com/davidouagne/datahub-yaml-source/issues/58)
* upload coverage to Codecov from the test job ([c802801](https://github.com/davidouagne/datahub-yaml-source/commit/c802801645373796a2b7ae2d4c804e0927582766))
* upload coverage to Codecov from the test job ([7062fb4](https://github.com/davidouagne/datahub-yaml-source/commit/7062fb44a1555494f7bc2d468a9d80f476429ea2))
