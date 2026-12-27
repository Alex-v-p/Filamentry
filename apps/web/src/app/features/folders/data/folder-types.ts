import type { components } from '../../../core/api/generated/api';

type Schemas = components['schemas'];

export type Folder = Schemas['FolderOut'];
export type FolderState = Schemas['FolderOut']['state'];
export type FolderQuestion = Schemas['FolderQuestionOut'];
export type FolderFile = Schemas['FolderFileOut'];
export type LeftOutFile = Schemas['LeftOutOut'];
export type TreeEntry = Schemas['TreeEntryOut'];
export type FirstLook = Schemas['FirstLookOut'];
export type Group = Schemas['FirstLookGroupOut'];
export type GroupStanding = Schemas['GroupStanding'];
export type FileInGroup = Schemas['FileInGroupOut'];
export type FileRole = Schemas['FileInGroupRole'];
export type GroupChoice = Schemas['GroupChoiceIn'];
export type CheckInterval = Schemas['CheckInterval'];
