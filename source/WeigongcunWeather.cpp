// Copyright (c) 2024 Computer Vision Center (CVC) at the Universitat Autonoma
// de Barcelona (UAB).
//
// This work is licensed under the terms of the MIT license.
// For a copy, see <https://opensource.org/licenses/MIT>.

#include "Carla/Weather/WeigongcunWeather.h"

#include "Carla.h"

#include <util/ue-header-guard-begin.h>
#include "Camera/PlayerCameraManager.h"
#include "Components/DirectionalLightComponent.h"
#include "Components/ExponentialHeightFogComponent.h"
#include "Components/SkyAtmosphereComponent.h"
#include "Components/SkyLightComponent.h"
#include "Components/StaticMeshComponent.h"
#include "Engine/World.h"
#include "EngineUtils.h"
#include "Kismet/GameplayStatics.h"
#include "Kismet/KismetMaterialLibrary.h"
#include "Materials/MaterialParameterCollection.h"
#include "Particles/ParticleSystem.h"
#include "Particles/ParticleSystemComponent.h"
#include "UObject/ConstructorHelpers.h"
#include "UObject/UObjectIterator.h"
#include <util/ue-header-guard-end.h>

AWeigongcunWeather::AWeigongcunWeather(
    const FObjectInitializer &ObjectInitializer)
  : Super(ObjectInitializer)
{
  PrimaryActorTick.bCanEverTick = true;
  PrimaryActorTick.bStartWithTickEnabled = true;
}

void AWeigongcunWeather::BeginPlay()
{
  Super::BeginPlay();
  CacheLightComponents();

  WeatherParameters = LoadObject<UMaterialParameterCollection>(
      nullptr,
      TEXT("/Game/Carla/Blueprints/Weather/Materials/WeatherMaterialParameters.WeatherMaterialParameters"));
  WetRoadMaterial = LoadObject<UMaterialInterface>(
      nullptr,
      TEXT("/Game/Carla/Static/GenericMaterials/WetPavement/MI_WetAsphalt01.MI_WetAsphalt01"));

  UParticleSystem *RainTemplate = LoadObject<UParticleSystem>(
      nullptr, TEXT("/Game/Carla/Static/Particles/rain/PS_Rain.PS_Rain"));
  if (RainTemplate != nullptr)
  {
    RainParticles = NewObject<UParticleSystemComponent>(this, TEXT("RainParticles"));
    RainParticles->SetupAttachment(RootComponent);
    RainParticles->SetTemplate(RainTemplate);
    RainParticles->SetCollisionEnabled(ECollisionEnabled::NoCollision);
    RainParticles->bAutoActivate = false;
    RainParticles->RegisterComponent();
    RainParticles->SetVisibility(false);
  }

  ApplyCurrentWeather();
}

void AWeigongcunWeather::CacheLightComponents()
{
  SunLight = nullptr;
  MoonLight = nullptr;
  SkyLight = nullptr;
  HeightFog = nullptr;
  SkyAtmosphere = nullptr;

  for (TActorIterator<AActor> It(GetWorld()); It; ++It)
  {
    TArray<UDirectionalLightComponent *> DirectionalLights;
    It->GetComponents<UDirectionalLightComponent>(DirectionalLights);
    for (UDirectionalLightComponent *Light : DirectionalLights)
    {
      if (Light->GetName().Contains(TEXT("Moon")))
      {
        MoonLight = Light;
      }
      else if (SunLight == nullptr)
      {
        // Raw levels use names like "LightComponent0"/"DirectionalLight_0";
        // treat the first non-moon directional light as the sun.
        SunLight = Light;
      }
    }

    if (SkyLight == nullptr)
    {
      SkyLight = It->FindComponentByClass<USkyLightComponent>();
    }
    if (HeightFog == nullptr)
    {
      HeightFog = It->FindComponentByClass<UExponentialHeightFogComponent>();
    }
    if (SkyAtmosphere == nullptr)
    {
      SkyAtmosphere = It->FindComponentByClass<USkyAtmosphereComponent>();
    }
  }
}

void AWeigongcunWeather::ApplyCurrentWeather()
{
  const FWeatherParameters &CurrentWeather = GetCurrentWeather();

  if (bHasAppliedWeather &&
      FMath::IsNearlyEqual(LastAppliedWeather.SunAltitudeAngle,
                           CurrentWeather.SunAltitudeAngle, 0.01f) &&
      FMath::IsNearlyEqual(LastAppliedWeather.SunAzimuthAngle,
                           CurrentWeather.SunAzimuthAngle, 0.01f) &&
      FMath::IsNearlyEqual(LastAppliedWeather.FogDensity,
                           CurrentWeather.FogDensity, 0.01f) &&
      FMath::IsNearlyEqual(LastAppliedWeather.Cloudiness,
                           CurrentWeather.Cloudiness, 0.01f) &&
      FMath::IsNearlyEqual(LastAppliedWeather.Precipitation,
                           CurrentWeather.Precipitation, 0.01f) &&
      FMath::IsNearlyEqual(LastAppliedWeather.PrecipitationDeposits,
                           CurrentWeather.PrecipitationDeposits, 0.01f) &&
      FMath::IsNearlyEqual(LastAppliedWeather.Wetness,
                           CurrentWeather.Wetness, 0.01f))
  {
    return;
  }

  LastAppliedWeather = CurrentWeather;
  bHasAppliedWeather = true;

  const float Altitude = CurrentWeather.SunAltitudeAngle;
  const float Azimuth = CurrentWeather.SunAzimuthAngle;
  const float SunHeight =
      FMath::Clamp(FMath::Sin(FMath::DegreesToRadians(Altitude)), 0.0f, 1.0f);
  const bool bDay = Altitude > -1.0f;

  if (SunLight != nullptr)
  {
    if (bDay)
    {
      SunLight->SetIntensity(8.0f * FMath::Max(0.05f, SunHeight));
      SunLight->SetLightColor(FLinearColor::White);
    }
    else
    {
      // Faint moon fill so the scene is still readable at night.
      SunLight->SetIntensity(1.1f);
      SunLight->SetLightColor(FLinearColor(0.45f, 0.55f, 1.0f));
    }
    SunLight->SetVisibility(true);
  }

  if (MoonLight != nullptr)
  {
    MoonLight->SetWorldRotation(
        FRotator(-Altitude + 180.0f, Azimuth + 180.0f, 0.0f));
    MoonLight->SetIntensity(bDay ? 0.0f : 0.15f);
    MoonLight->SetVisibility(!bDay);
  }

  if (SkyLight != nullptr)
  {
    SkyLight->SetIntensity(bDay ? FMath::Lerp(0.4f, 1.0f, SunHeight) : 0.28f);
    SkyLight->SetLightColor(
        bDay ? FLinearColor::White : FLinearColor(0.25f, 0.35f, 0.6f));
  }

  if (HeightFog != nullptr)
  {
    HeightFog->SetFogDensity(
        FMath::Max(0.0002f, CurrentWeather.FogDensity * 0.0002f));
    HeightFog->SetFogInscatteringColor(
        bDay ? FLinearColor(0.55f, 0.65f, 0.85f)
             : FLinearColor(0.01f, 0.015f, 0.03f));
    HeightFog->SetFogHeightFalloff(
        FMath::Max(0.01f, CurrentWeather.FogFalloff * 0.01f));
  }

  if (SkyAtmosphere != nullptr)
  {
    SkyAtmosphere->SetVisibility(bDay);
    if (bDay)
    {
      SkyAtmosphere->SetRayleighScatteringScale(1.0f);
      SkyAtmosphere->SetMieScatteringScale(1.0f);
    }
  }

  if (WeatherParameters != nullptr)
  {
    UKismetMaterialLibrary::SetScalarParameterValue(
        this, WeatherParameters, TEXT("Wetness"),
        FMath::Clamp(CurrentWeather.Wetness / 100.0f, 0.0f, 1.0f));
    UKismetMaterialLibrary::SetScalarParameterValue(
        this, WeatherParameters, TEXT("Puddles"),
        FMath::Clamp(CurrentWeather.PrecipitationDeposits / 100.0f, 0.0f, 1.0f));
  }

  SetRoadWetness(CurrentWeather.Wetness);
}

void AWeigongcunWeather::UpdateRain()
{
  if (RainParticles == nullptr)
  {
    return;
  }

  const FWeatherParameters &CurrentWeather = GetCurrentWeather();
  const float Precipitation = CurrentWeather.Precipitation;

  if (Precipitation <= 0.1f)
  {
    if (RainParticles->IsActive())
    {
      RainParticles->Deactivate();
    }
    RainParticles->SetVisibility(false);
    return;
  }

  if (!RainParticles->IsActive())
  {
    RainParticles->Activate(true);
  }
  RainParticles->SetVisibility(true);
  RainParticles->SetFloatParameter(TEXT("RainDensity"), FMath::Clamp(Precipitation, 0.0f, 100.0f));
  RainParticles->SetFloatParameter(TEXT("RainVelocity"),
      FMath::Lerp(700.0f, 1900.0f, FMath::Clamp(Precipitation / 100.0f, 0.0f, 1.0f)));

  // Keep the emitter volume around the viewer, not at the world origin.
  FVector Target = GetActorLocation();
  if (APlayerCameraManager *CameraManager =
          UGameplayStatics::GetPlayerCameraManager(this, 0))
  {
    Target = CameraManager->GetCameraLocation();
  }
  Target.Z += 500.0f;
  RainParticles->SetWorldLocation(Target);
}

void AWeigongcunWeather::SetRoadWetness(float Wetness)
{
  const bool bShouldBeWet = Wetness >= 30.0f;
  if (bShouldBeWet == bRoadMaterialsWet)
  {
    return;
  }

  if (!bShouldBeWet)
  {
    RestoreRoadMaterials();
    return;
  }

  if (WetRoadMaterial == nullptr)
  {
    return;
  }

  for (TObjectIterator<UStaticMeshComponent> It; It; ++It)
  {
    UStaticMeshComponent *Component = *It;
    if (Component == nullptr || Component->GetWorld() != GetWorld())
    {
      continue;
    }

    for (int32 MaterialIndex = 0; MaterialIndex < Component->GetNumMaterials(); ++MaterialIndex)
    {
      UMaterialInterface *Material = Component->GetMaterial(MaterialIndex);
      if (Material == nullptr || Material == WetRoadMaterial)
      {
        continue;
      }

      const FString MaterialName = Material->GetName();
      if (MaterialName.Contains(TEXT("Road_Asphalt")) ||
          MaterialName.Contains(TEXT("AsphaltRough")) ||
          MaterialName.Contains(TEXT("StagingRoad")))
      {
        FRoadMaterialOverride Override;
        Override.Component = Component;
        Override.MaterialIndex = MaterialIndex;
        Override.OriginalMaterial = Material;
        RoadMaterialOverrides.Add(Override);
        Component->SetMaterial(MaterialIndex, WetRoadMaterial);
      }
    }
  }
  bRoadMaterialsWet = true;
}

void AWeigongcunWeather::RestoreRoadMaterials()
{
  for (const FRoadMaterialOverride &Override : RoadMaterialOverrides)
  {
    UStaticMeshComponent *Component = Override.Component.Get();
    UMaterialInterface *Original = Override.OriginalMaterial.Get();
    if (Component != nullptr && Original != nullptr)
    {
      Component->SetMaterial(Override.MaterialIndex, Original);
    }
  }
  RoadMaterialOverrides.Reset();
  bRoadMaterialsWet = false;
}

void AWeigongcunWeather::Tick(float DeltaSeconds)
{
  Super::Tick(DeltaSeconds);
  if (SunLight == nullptr)
  {
    CacheLightComponents();
    bHasAppliedWeather = false;
  }
  ApplyCurrentWeather();
  UpdateRain();

  // Sensors (including the viewer camera) are usually created after the
  // scenario has already called world.set_weather(). Re-notify periodically so
  // the precipitation screen-drop blendable also reaches cameras created later.
  const float Precipitation = GetCurrentWeather().Precipitation;
  if (Precipitation > 0.0f)
  {
    const float Now = GetWorld() != nullptr ? GetWorld()->GetTimeSeconds() : 0.0f;
    if (Now - LastRainNotifyTime > 0.5f)
    {
      NotifyWeather();
      LastRainNotifyTime = Now;
    }
  }
  else
  {
    LastRainNotifyTime = -100.0f;
  }
}





